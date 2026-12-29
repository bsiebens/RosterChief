"""Scorekeeper links. Organisers (``tournaments.operate_tournaments``) make and revoke one per field under ``/tournaments``. The person with
the link needs no account: ``/public/tournaments/{slug}/score/{token}`` trades the PIN for an access token (``X-Scorekeeper-Access``) that
allows following the games of that one field: start, timeline, final score. A completed game is closed to them; only staff reopen it."""

import uuid

from django.core.cache import cache
from django.db import connection, transaction
from ninja import Field, Router, Schema
from ninja.errors import HttpError

from api.auth import AUTHENTICATORS
from api.routers import tournaments_common as c
from api.routers.public_registration import _address, _count, _too_many
from api.routers.tournaments_competition import GoaliesIn, _match, record_score, start_match
from api.routers.tournaments_timeline import add_event, change_event, remove_event, timeline_doc
from api.schemas_tournaments import EventIn, EventPatch, ResultIn
from formbuilder.services.management import Conflict
from tournaments.models import Match, MatchEvent, Tournament, TournamentScorekeeper
from tournaments.services import scorekeeper

router = Router(auth=AUTHENTICATORS)
public = Router(auth=None)

#: Wrong PINs allowed per window: per client address, and per link whatever the address (six digits must not be guessable).
PER_ADDRESS, PER_LINK, WINDOW = 10, 30, 600


# --- organisers ------------------------------------------------------------------------------------------------------------


def _link_out(link: TournamentScorekeeper | None) -> dict | None:
    return None if link is None else {"token": link.token, "pin": link.pin}


def _field(tournament, field_id):
    return c.get_or_404(tournament.fields.all(), pk=field_id)


@router.get("/{tournament_id}/scorekeepers", summary="The scorekeeper link of every field", operation_id="tournaments_scorekeepers")
def links(request, tournament_id: uuid.UUID):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    return {"open": scorekeeper.is_open(t), "results": [{"field": c.ref(f), "link": _link_out(getattr(f, "scorekeeper", None))} for f in t.fields.select_related("scorekeeper")]}


@router.post("/{tournament_id}/scorekeepers/{field_id}", summary="Make a new link and PIN for a field (the old one stops working)", operation_id="tournaments_scorekeeper_create", response={201: dict})
def create_link(request, tournament_id: uuid.UUID, field_id: uuid.UUID):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    field = _field(t, field_id)
    with transaction.atomic():
        TournamentScorekeeper.objects.filter(field=field).delete()
        link = TournamentScorekeeper.objects.create(tournament=t, field=field)
    return 201, _link_out(link)


@router.delete("/{tournament_id}/scorekeepers/{field_id}", summary="Revoke the link of a field", operation_id="tournaments_scorekeeper_delete", response={204: None})
def delete_link(request, tournament_id: uuid.UUID, field_id: uuid.UUID):
    c.gate_operate(request)
    TournamentScorekeeper.objects.filter(field=_field(c.get_tournament(tournament_id), field_id)).delete()
    return 204, None


# --- the scorekeeper ---------------------------------------------------------------------------------------------------------


class AccessIn(Schema):
    pin: str = Field(min_length=1, max_length=12)
    name: str = Field(min_length=1, max_length=80)


def _link(request, slug, token) -> TournamentScorekeeper:
    c.public_gate(request)
    return c.get_or_404(TournamentScorekeeper.objects.select_related("tournament", "field"), token=token, tournament__slug=slug)


def _open(link):
    if not scorekeeper.is_open(link.tournament):
        raise HttpError(403, "closed")


def _session(request, slug, token) -> tuple[TournamentScorekeeper, str]:
    link = _link(request, slug, token)
    _open(link)
    name = scorekeeper.scorekeeper_name(link, request.headers.get("X-Scorekeeper-Access"))
    if name is None:
        raise HttpError(401, "pin_required")
    return link, name


def _games(link):
    return Match.objects.filter(stage__tournament=link.tournament, field=link.field)


def _game(link, match_id) -> Match:
    c.get_or_404(_games(link), pk=match_id)
    return _match(match_id)


def _locked_game(link, match_id, *statuses) -> Match:
    """The game, row-locked until the surrounding transaction ends, so two devices cannot both change it."""
    c.get_or_404(_games(link).select_for_update(of=("self",)), pk=match_id)
    match = _match(match_id)
    if match.status not in statuses:
        raise Conflict("This game is closed or has not started yet. Ask the organisers.", "not_open")
    return match


@public.get("/{slug}/score/{token}", summary="What a scorekeeper link is for", operation_id="public_tournaments_scorekeeper")
def info(request, slug: str, token: str):
    link = _link(request, slug, token)
    t: Tournament = link.tournament
    return {
        "tournament": {"name": t.name, "start_date": t.start_date, "end_date": t.end_date, "clock_direction": t.clock_direction},
        "field": c.ref(link.field), "open": scorekeeper.is_open(t),
    }  # fmt: skip


@public.post("/{slug}/score/{token}/access", summary="Trade the PIN and your name for an access token", operation_id="public_tournaments_scorekeeper_access")
def access(request, slug: str, token: str, payload: AccessIn):
    link = _link(request, slug, token)
    _open(link)
    name = payload.name.strip()
    if not name:
        raise HttpError(422, "name_required")
    keys = [(f"tournament:pin:{connection.tenant.schema_name}:{link.pk}:{_address(request)}", PER_ADDRESS), (f"tournament:pin:{connection.tenant.schema_name}:{link.pk}", PER_LINK)]
    if any(cache.get(key, 0) >= limit for key, limit in keys):
        return _too_many(WINDOW)
    if not scorekeeper.pin_ok(link, payload.pin):
        for key, limit in keys:
            _count(key, limit, WINDOW)
        raise HttpError(401, "wrong_pin")
    return {"access": scorekeeper.make_access(link, name)}


@public.get("/{slug}/score/{token}/matches", summary="The games of the field", operation_id="public_tournaments_scorekeeper_matches")
def matches(request, slug: str, token: str):
    link, _name = _session(request, slug, token)
    rows = list(_games(link).select_related("stage", "group", "field", "home_team__team", "away_team__team", "home_source_match", "away_source_match", "home_source_group", "away_source_group").order_by("scheduled_start", "round_number", "sequence"))
    c.prime_matches(rows)
    return {"results": [c.match_out(m) for m in rows]}


@public.get("/{slug}/score/{token}/matches/{match_id}/events", summary="A game with its timeline and rosters", operation_id="public_tournaments_scorekeeper_game")
def game(request, slug: str, token: str, match_id: uuid.UUID):
    link, _name = _session(request, slug, token)
    return timeline_doc(_game(link, match_id))


@public.post("/{slug}/score/{token}/matches/{match_id}/start", summary="Start a game", operation_id="public_tournaments_scorekeeper_start")
def start(request, slug: str, token: str, match_id: uuid.UUID, payload: GoaliesIn | None = None):
    link, _name = _session(request, slug, token)
    with transaction.atomic():
        return start_match(_locked_game(link, match_id, Match.Status.SCHEDULED), payload)


@public.post("/{slug}/score/{token}/matches/{match_id}/events", summary="Add a goal, penalty ...", operation_id="public_tournaments_scorekeeper_event_create", response={201: dict})
def create_event(request, slug: str, token: str, match_id: uuid.UUID, payload: EventIn):
    link, _name = _session(request, slug, token)
    with transaction.atomic():
        return 201, add_event(_locked_game(link, match_id, Match.Status.IN_PROGRESS), payload)


def _event_of(link, event_id) -> tuple[MatchEvent, Match]:
    event = c.get_or_404(MatchEvent.objects.filter(match__in=_games(link)), pk=event_id)
    return event, _locked_game(link, event.match_id, Match.Status.IN_PROGRESS)


@public.patch("/{slug}/score/{token}/matches/events/{event_id}", summary="Correct a timeline event", operation_id="public_tournaments_scorekeeper_event_update")
def update_event(request, slug: str, token: str, event_id: uuid.UUID, payload: EventPatch):
    link, _name = _session(request, slug, token)
    with transaction.atomic():
        return change_event(*_event_of(link, event_id), payload)


@public.delete("/{slug}/score/{token}/matches/events/{event_id}", summary="Remove a timeline event", operation_id="public_tournaments_scorekeeper_event_delete")
def delete_event(request, slug: str, token: str, event_id: uuid.UUID):
    link, _name = _session(request, slug, token)
    with transaction.atomic():
        return remove_event(*_event_of(link, event_id))


@public.post("/{slug}/score/{token}/matches/{match_id}/result", summary="Enter the final score and close the game", operation_id="public_tournaments_scorekeeper_result")
def result(request, slug: str, token: str, match_id: uuid.UUID, payload: ResultIn):
    link, name = _session(request, slug, token)
    with transaction.atomic():
        return record_score(_locked_game(link, match_id, Match.Status.IN_PROGRESS), payload, entered_by=name)
