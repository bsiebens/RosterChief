"""Printed planning of a tournament: the referee planning (everyone, and a sheet per referee), the officials' bench reference (every game
with room to note the score) and the programme poster to hang around the venue."""

import base64
import io
import itertools
from pathlib import Path

from django.utils import timezone

from shop.services.invoices import _logo_uri

from ..models import DressingRoomAssignment, Match, MatchAttributeValue, ScheduleBlock
from . import referees as referees_svc
from .pdf import PDFUnavailable, _write_pdf

__all__ = ["PDFUnavailable", "bench_context", "bench_pdf", "personal_context", "personal_pdf", "planning_context", "planning_pdf", "poster_context", "poster_pdf"]


def _stage_label(match: Match) -> str:
    """"Group A · Round 1": where in the tournament a game belongs."""
    parts = [match.group.name if match.group_id else match.stage.name]
    if match.round_label:
        parts.append(match.round_label)
    return " · ".join(parts)


def _game_row(game) -> dict:
    match = game.match
    return {
        "match_id": match.pk, "start": game.start, "end": game.end, "field": match.field.name if match.field_id else "", "field_id": match.field_id, "stage": _stage_label(match),
        "home": match.home_display, "away": match.away_display, "leg": None if game.periods else match.leg_number,
    }  # fmt: skip


def _by_day(rows: list[dict]) -> list[dict]:
    return [{"date": date, "rows": list(group)} for date, group in itertools.groupby(sorted(rows, key=lambda r: (r["start"], r.get("field", ""))), key=lambda r: r["start"].date())]


def planning_context(tournament) -> dict:
    plan = referees_svc.plan_of(tournament)
    rows = [{**_game_row(p.game), "referees": [s.name for s in p.slots], "open": range(p.missing)} for p in plan.games]
    workload = []
    for person in plan.people:
        games = plan.doing[person.referee.pk]
        workload.append({"name": person.referee.display_name, "games": len(games), "minutes": sum(g.minutes for g in games)})
    varies = any(referees_svc.required(p.game, plan.rules) != plan.rules.per_match for p in plan.games)
    return {"days": _by_day(rows), "workload": workload, "open_places": sum(p.missing for p in plan.games), "rules": plan.rules, "per_match": plan.rules.per_match, "per_match_varies": varies}


def personal_context(tournament, referee=None) -> dict:
    """One sheet per referee: their games per day with the colleagues on each, the breaks between them and their time off."""
    plan = referees_svc.plan_of(tournament)
    colleagues = {p.game.match.pk: p.slots for p in plan.games}
    sheets = []
    for person in plan.people:
        pool = person.referee
        if referee is not None and pool.pk != referee.pk:
            continue
        rows, previous = [], None
        for game in plan.doing[pool.pk]:
            gap = None
            if previous is not None and previous.date == game.date and game.start > previous.end:
                free = game.start - previous.end
                gap = {"minutes": int(free.total_seconds() // 60), "is_break": free >= plan.rules.break_time}
            rows.append({**_game_row(game), "colleagues": [s.name for s in colleagues[game.match.pk] if s.referee_id != pool.pk], "gap": gap})
            previous = game
        off = [{"start": start, "end": end} for start, end in sorted(person.off)]
        sheets.append({"name": pool.display_name, "note": pool.note, "days": _by_day(rows), "game_count": len(rows), "off": off})
    return {"sheets": sheets}


def _rooms(tournament) -> dict:
    """Team id -> the names of its dressing rooms."""
    out: dict = {}
    for a in DressingRoomAssignment.objects.filter(tournament_team__tournament=tournament, tournament_team__withdrawn_at__isnull=True).select_related("dressing_room").order_by("dressing_room__name"):
        names = out.setdefault(a.tournament_team_id, [])
        if a.dressing_room.name not in names:
            names.append(a.dressing_room.name)
    return out


def _team_colour(team, club_colour: str) -> str:
    """The colour next to a team's name: its own, the club's for a club team; empty while a side is not decided."""
    if team is None:
        return ""
    return team.foreign_primary_color or (club_colour if team.team_id else "")


def _block_rows(tournament) -> list[dict]:
    """The schedule's blocks (lunch, ceremony ...) at their real times, one row per distinct title, time and place. Private blocks are not printed."""
    rows: dict = {}
    for block in tournament.schedule_blocks.filter(is_private=False).select_related("field").prefetch_related("teams"):
        lunch = block.kind == ScheduleBlock.Kind.LUNCH
        start = timezone.localtime(block.lunch_start if lunch and block.lunch_start else block.starts_at)
        end = timezone.localtime(block.lunch_end if lunch and block.lunch_end else block.ends_at)
        place = block.location or (tournament.lunch_location if lunch else "")
        new = {"block": True, "title": block.title, "start": start, "end": end, "location": place, "field": block.field.name if block.field_id else "", "field_id": block.field_id, "teams": []}
        row = rows.setdefault((block.title, start, end, place, block.field_id), new)
        row["teams"] += [team.display_name for team in block.teams.all()]
    return list(rows.values())


def _extras(match, attributes, values: dict) -> dict:
    """What the bench notes besides the score: overtime and penalty shots for a game that needs a winner, and the tournament's own
    match statistics (home and away), filled in where already recorded."""
    needs_winner = not match.stage.allows_draws and match.leg_of_id is None
    shootout = needs_winner and match.stage.uses_penalty_shots
    recorded = match.penalty_home is not None and match.penalty_away is not None
    stats = []
    for attribute in attributes:
        home, away = values.get((match.pk, attribute.pk), ("", ""))
        stats.append({"name": attribute.name, "home": home, "away": away})
    return {
        "overtime": needs_winner, "went_to_overtime": match.went_to_overtime, "shootout": shootout or recorded,
        "penalty_home": match.penalty_home if recorded else "", "penalty_away": match.penalty_away if recorded else "", "stats": stats,
    }  # fmt: skip


def bench_context(tournament, field=None) -> dict:
    rooms = _rooms(tournament)
    attributes = list(tournament.match_attributes.all())
    values = {(v.match_id, v.attribute_id): (v.home_value, v.away_value) for v in MatchAttributeValue.objects.filter(attribute__tournament=tournament)}
    plan = referees_svc.plan_of(tournament)
    rows = []
    # the bench fills in a score per period, so a game in periods gets a line for each
    for planned, game in ((p, g) for p in plan.games for g in p.game.periods or (p.game,)):
        match = game.match
        if field is not None and match.field_id != field.pk:
            continue
        played = match.score_home is not None and match.score_away is not None
        rows.append({
            **_game_row(game), "referees": [s.name for s in planned.slots], "home_rooms": rooms.get(match.home_team_id, []), "away_rooms": rooms.get(match.away_team_id, []),
            "score_home": match.score_home if played else "", "score_away": match.score_away if played else "", **_extras(match, attributes, values),
        })  # fmt: skip
    rows += [r for r in _block_rows(tournament) if field is None or r["field_id"] in (None, field.pk)]
    return {"days": _by_day(rows), "field": field}


FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
DEFAULT_COLOUR = "#14213d"


def _data_uri(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def qr_uri(url: str) -> str:
    """A QR code of ``url`` as an SVG, sharp at any print size."""
    import qrcode
    from qrcode.image.svg import SvgPathImage

    buffer = io.BytesIO()
    qrcode.make(url, image_factory=SvgPathImage, border=0, error_correction=qrcode.constants.ERROR_CORRECT_M).save(buffer)
    return _data_uri("image/svg+xml", buffer.getvalue())


def _text_on(colour: str) -> str:
    """Black or white, whichever reads better on ``colour`` (``#rrggbb``)."""
    red, green, blue = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return "#111111" if 0.299 * red + 0.587 * green + 0.114 * blue > 150 else "#ffffff"


def _branding(club) -> dict:
    colour = club.primary_color or DEFAULT_COLOUR
    return {"colour": colour, "on_colour": club.primary_text_color or _text_on(colour), "logo": _logo_uri(club)}


def _sponsor_logos(tournament) -> list[dict]:
    out = []
    for sponsor in tournament.sponsors.order_by("position", "name"):
        out.append({"name": sponsor.name, "logo": _logo_uri(sponsor)})
    return out


def _fonts() -> list[dict]:
    """The bundled Barlow faces for ``@font-face``: family, weight, file URL."""
    faces = []
    for path in sorted(FONT_DIR.glob("*.woff2")):
        family = "Poster Condensed" if "condensed" in path.name else "Poster Text"
        faces.append({"family": family, "weight": path.stem.split("-")[-2], "url": path.as_uri()})
    return faces


def poster_context(tournament, club_colour: str = DEFAULT_COLOUR) -> dict:
    """Per day a grid: one line per start time with a column per field; blocks take a line across."""
    games = referees_svc.games_of(tournament)
    blocks = _block_rows(tournament)
    days = []
    for date in sorted({g.date for g in games} | {b["start"].date() for b in blocks}):
        day_games = [g for g in games if g.date == date]
        columns = sorted({(g.match.field.name, g.match.field_id) for g in day_games if g.match.field_id}, key=lambda c: c[0])
        if any(not g.match.field_id for g in day_games) or not columns:
            columns.append(("", None))
        lines = []
        for start, group in itertools.groupby(day_games, key=lambda g: g.start):
            group = list(group)
            cells = [[{**_game_row(g), "home_colour": _team_colour(g.match.home_team, club_colour), "away_colour": _team_colour(g.match.away_team, club_colour)} for g in group if g.match.field_id == field_id] for _, field_id in columns]
            lines.append({"start": start, "cells": cells})
        lines += [{**b} for b in blocks if b["start"].date() == date]
        lines.sort(key=lambda line: (line["start"], 0 if line.get("block") else 1))
        days.append({"date": date, "columns": [name for name, _ in columns], "span": len(columns), "lines": lines, "dense": len(lines) > (14 if len(columns) == 1 else 7)})
    rooms = _rooms(tournament)
    teams = tournament.teams.filter(withdrawn_at__isnull=True).select_related("team")
    room_list = sorted(({"team": t.display_name, "rooms": rooms[t.pk]} for t in teams if t.pk in rooms), key=lambda r: r["team"].casefold())
    return {"days": days, "room_list": room_list}


def planning_pdf(club, tournament) -> bytes:
    return _write_pdf("tournaments/pdf/referee_planning.html", {"club": club, "tournament": tournament, **planning_context(tournament)})


def personal_pdf(club, tournament, referee=None) -> bytes:
    return _write_pdf("tournaments/pdf/referee_sheets.html", {"club": club, "tournament": tournament, **personal_context(tournament, referee)})


def bench_pdf(club, tournament, field=None) -> bytes:
    return _write_pdf("tournaments/pdf/bench.html", {"club": club, "tournament": tournament, **bench_context(tournament, field)})


def poster_pdf(club, tournament, size: str, url: str) -> bytes:
    """``url`` is the tournament's public page: printed as people type it and as a QR code."""
    brand = _branding(club)
    dates = tournament.date_range()
    context = {
        "club": club, "tournament": tournament, "size": "A3" if size == "a3" else "A4", "large": size == "a3", **brand, "fonts": _fonts(),
        "address": url.split("://", 1)[-1], "qr": qr_uri(url), "first_day": dates[0] if dates else None, "last_day": dates[-1] if len(dates) > 1 else None,
        "venue": tournament.location, "sponsors": _sponsor_logos(tournament), **poster_context(tournament, brand["colour"]),
    }  # fmt: skip
    return _write_pdf("tournaments/pdf/poster.html", context)
