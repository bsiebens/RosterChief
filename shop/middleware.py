"""Cross-origin access to the public store (``/api/v1/public/store``) for websites that embed it.

* Reading the status and the products (GET) is open to every origin (``Access-Control-Allow-Origin: *``, no credentials involved).
* Everything else (placing an order, paying, an order's receipt) answers only origins the club listed in its shop settings: the allowed origin
  is echoed back, any other gets no CORS headers and the browser refuses to send or read it. Preflight requests follow the same rule.
Every response under the prefix says ``Vary: Origin``: the status answers differently per origin and a shared cache must not hand one website's
copy (or a copy made without an ``Origin`` header) to another.
Runs after the tenant is known (the list is per club)."""

import re

from django.http import HttpResponse
from django_tenants.utils import get_public_schema_name

from shop.services import embed

PREFIX = "/api/v1/public/store"
OPEN_READS = re.compile(r"/api/v1/public/store(?:/(?:status|products/[^/]+))?/?")


def _vary(response):
    if "origin" not in response.get("Vary", "").lower():
        response["Vary"] = f"{response['Vary']}, Origin" if response.has_header("Vary") else "Origin"


class PublicStoreCorsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if not (path == PREFIX or path.startswith(PREFIX + "/")):
            return self.get_response(request)
        origin = request.headers.get("Origin")
        tenant = getattr(request, "tenant", None)
        if not origin or tenant is None or tenant.schema_name == get_public_schema_name():
            response = self.get_response(request)
            _vary(response)
            return response
        if OPEN_READS.fullmatch(path):
            allow = "*"
        else:
            allow = origin if embed.origin_allowed(origin) else None
        response = HttpResponse(status=204) if request.method == "OPTIONS" else self.get_response(request)
        if allow:
            response["Access-Control-Allow-Origin"] = allow
            response["Access-Control-Expose-Headers"] = "Retry-After"
            if request.method == "OPTIONS":
                response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
                response["Access-Control-Allow-Headers"] = "Content-Type"
                response["Access-Control-Max-Age"] = "600"
        _vary(response)
        return response
