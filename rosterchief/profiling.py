"""Development-only request profiler for the JSON API, which the Django Debug Toolbar cannot show (it only attaches to HTML pages).

Every request gets one log line on ``rosterchief.perf``::

    GET /api/v1/portal/home 200 412ms · db 38 queries 120ms · 12 repeated

Slow or chatty requests (``SLOW_MS`` / ``MANY_QUERIES``) also list the queries that repeat (the usual sign of an N+1: the same SQL with
different values) and the slowest ones. In development the same numbers go out as ``X-DB-Queries`` and ``Server-Timing`` headers, so the browser's
network tab shows them per call. Always on with ``DEBUG``; in production only while ``ROSTERCHIEF_QUERY_LOG=True`` (see ``settings.QUERY_PROFILER``), and then it logs to a file only
(no headers). The log holds paths and SQL with placeholders, never query values."""

import logging
import re
import time
from collections import Counter

from django.conf import settings
from django.db import connection

logger = logging.getLogger("rosterchief.perf")

SLOW_MS = 300
MANY_QUERIES = 20
SKIP_PREFIXES = ("/static/", "/media/", "/__debug__/", "/healthz")
_LITERALS = re.compile(r"'(?:[^']|'')*'|\b\d+\b|%s")
_LISTS = re.compile(r"\((?:\s*(?:\?|%s|'[^']*'|\d+)\s*,?)+\)")


def _shape(sql: str) -> str:
    """The SQL with its values taken out, so the same query for different rows compares equal."""
    return _LITERALS.sub("?", _LISTS.sub("(?)", sql))[:300]


class QueryProfilerMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(SKIP_PREFIXES):
            return self.get_response(request)
        queries: list[tuple[str, float]] = []

        def record(execute, sql, params, many, context):
            if sql.startswith("SET search_path"):  # django-tenants switching schema: not a query of the view
                return execute(sql, params, many, context)
            started = time.perf_counter()
            try:
                return execute(sql, params, many, context)
            finally:
                queries.append((sql, (time.perf_counter() - started) * 1000))

        started = time.perf_counter()
        with connection.execute_wrapper(record):
            response = self.get_response(request)
        total = (time.perf_counter() - started) * 1000
        db_ms = sum(ms for _sql, ms in queries)
        shapes = Counter(_shape(sql) for sql, _ms in queries)
        repeated = sum(count - 1 for count in shapes.values() if count > 1)

        if settings.DEBUG:  # the headers are a development aid; in production the numbers only go to the log file
            response["X-DB-Queries"] = str(len(queries))
            response["Server-Timing"] = f'db;dur={db_ms:.0f};desc="{len(queries)} queries", total;dur={total:.0f}'
        line = f"{request.method} {request.path} {response.status_code} {total:.0f}ms · db {len(queries)} queries {db_ms:.0f}ms · {repeated} repeated"
        if total >= SLOW_MS or len(queries) >= MANY_QUERIES:
            lines = [line]
            lines += [f"    {count}x  {shape}" for shape, count in shapes.most_common(5) if count > 1]
            lines += [f"    {ms:.0f}ms  {sql[:300]}" for sql, ms in sorted(queries, key=lambda row: -row[1])[:3]]
            logger.warning("\n".join(lines))
        else:
            logger.info(line)
        return response
