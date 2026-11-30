"""``/tournaments/{id}/referees``: the pool of referees of a tournament, how many a game needs and the breaks they get, the planning
(generate, clear, change a game by hand) and its printouts. Reading needs either tournament permission, changing anything
``tournaments.operate_tournaments``. The planning rules live in ``tournaments.services.referees``."""

import uuid
from decimal import Decimal
from typing import Literal

from django.db import transaction
from django.http import HttpResponse
from django.utils.text import slugify
from ninja import Router

from api.auth import AUTHENTICATORS
from api.routers import tournaments_common as c
from api.schemas_tournaments import PoolFeeIn, PoolMatchRefereesIn, PoolMatchRequiredIn, PoolRefereeIn, PoolRefereePatch, PoolSettingsIn
from formbuilder.services.management import Conflict
from members.models import Member
from members.services.errors import Invalid
from registration.services.notifications import base_url
from tournaments.models import Match, TournamentReferee
from tournaments.services import printouts as pdf_svc
from tournaments.services import referee_payments as payments
from tournaments.services import referees as svc

router = Router(auth=AUTHENTICATORS)

SETTINGS = {"per_match": "referees_per_match", "max_consecutive": "referee_max_consecutive", "break_minutes": "referee_break_minutes", "turnaround_minutes": "referee_turnaround_minutes"}


def _time_off(rows) -> list[dict]:
    out = []
    for index, row in enumerate(sorted(rows, key=lambda r: (r.date, r.start))):
        if row.end <= row.start:
            raise Invalid("Time off must end after it starts.", {"unavailable": [f"Time off {index + 1} must end after it starts."]})
        out.append({"date": row.date.isoformat(), "start": f"{row.start:%H:%M}", "end": f"{row.end:%H:%M}"})
    return out


def _money(value):
    return None if value is None else f"{value:.2f}"


def doc(t) -> dict:
    plan = svc.plan_of(t, with_blocked=True)
    matches = [p.game.match for p in plan.games]
    c.prime_matches(matches)
    warned = {}
    for planned in plan.games:
        for slot in planned.slots:
            if slot.problems and slot.referee_id:
                warned[slot.referee_id] = warned.get(slot.referee_id, 0) + 1
    referees = []
    for person in plan.people:
        r = person.referee
        games = plan.doing[r.pk]
        referees.append({
            "id": r.pk, "member_id": r.member_id, "name": r.display_name, "is_external": r.member_id is None, "unavailable": r.unavailable, "max_games_per_day": r.max_games_per_day, "note": r.note,
            "fee": _money(r.fee), "amount": _money(payments.fee_of(t, r)),
            "game_count": len(games), "minutes": sum(int((g.end - g.start).total_seconds() // 60) for g in games), "warning_count": warned.get(r.pk, 0),
        })  # fmt: skip
    games = [
        {
            "match": c.match_out(p.game.match), "starts_at": p.game.start, "ends_at": p.game.end, "missing": p.missing,
            "required": svc.required(p.game, plan.rules), "required_override": p.game.match.referees_required,
            "referees": [{"referee_id": s.referee_id, "assignment_id": s.assignment.pk, "name": s.name, "auto": s.assignment.auto_assigned, "problems": s.problems} for s in p.slots],
            "blocked": {str(pk): why for pk, why in p.blocked.items()},
        }
        for p in plan.games
    ]  # fmt: skip
    return {
        "settings": {key: getattr(t, attr) for key, attr in SETTINGS.items()},
        "fee": _money(t.referee_fee),
        "total_amount": _money(sum((payments.fee_of(t, person.referee) for person in plan.people), Decimal("0"))),
        "referees": referees,
        "games": games,
        "open_places": sum(p.missing for p in plan.games),
        "warning_count": sum(1 for p in plan.games for s in p.slots if s.problems),
        "unscheduled_count": Match.objects.filter(stage__tournament=t, scheduled_start__isnull=True).exclude(status__in=[Match.Status.CANCELLED, Match.Status.WALKOVER]).count(),
    }


def _referee(t, referee_id) -> TournamentReferee:
    return c.get_or_404(TournamentReferee.objects.select_related("member"), pk=referee_id, tournament=t)


@router.get("/{tournament_id}/referees", summary="Referee pool, settings and the planning with its warnings", operation_id="tournaments_referees")
def overview(request, tournament_id: uuid.UUID):
    c.gate_view(request)
    return doc(c.get_tournament(tournament_id))


@router.put("/{tournament_id}/referees/settings", summary="Set referees per game and the breaks (replans nothing)", operation_id="tournaments_referee_settings")
def update_settings(request, tournament_id: uuid.UUID, payload: PoolSettingsIn):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    for key, attr in SETTINGS.items():
        setattr(t, attr, getattr(payload, key))
    t.save(update_fields=list(SETTINGS.values()))
    return doc(t)


@router.put("/{tournament_id}/referees/fee", summary="Set what each referee is paid for the tournament", operation_id="tournaments_referee_fee")
def update_fee(request, tournament_id: uuid.UUID, payload: PoolFeeIn):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    t.referee_fee = payload.fee
    t.save(update_fields=["referee_fee"])
    return doc(t)


@router.get("/{tournament_id}/referees/pdf/payment", summary="The payment form per referee (the whole pool, or one)", operation_id="tournaments_referee_payment_pdf")
def payment_pdf(request, tournament_id: uuid.UUID, referee_id: uuid.UUID | None = None, lang: Literal["en", "nl", "fr"] = "en"):
    c.gate_view(request)
    t = c.get_tournament(tournament_id)
    referee = None if referee_id is None else _referee(t, referee_id)
    suffix = "referee-payments" if referee is None else f"payment-{slugify(referee.display_name) or 'referee'}"
    return _pdf(lambda: payments.pdf(request.tenant, t, referee, lang), f"{t.slug}-{suffix}.pdf")


@router.post("/{tournament_id}/referees", summary="Add a referee to the pool: a member, or an outside referee by name", operation_id="tournaments_referee_create", response={201: dict})
def create_referee(request, tournament_id: uuid.UUID, payload: PoolRefereeIn):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    name = payload.external_name.strip()
    if (payload.member_id is None) == (not name):
        raise Invalid("Choose a member or give the name of an outside referee.", {"member_id": ["Choose a member or give a name."]})
    member = None
    if payload.member_id is not None:
        member = Member.objects.filter(pk=payload.member_id).first()
        if member is None:
            raise Invalid("Unknown member.", {"member_id": ["Unknown member."]})
    with transaction.atomic():
        type(t).objects.select_for_update().get(pk=t.pk)
        if member is not None and t.referee_pool.filter(member=member).exists():
            raise Invalid("This member is already in the pool.", {"member_id": ["This member is already in the pool."]})
        referee = TournamentReferee(tournament=t, member=member, external_name=name, unavailable=_time_off(payload.unavailable), max_games_per_day=payload.max_games_per_day, fee=payload.fee, note=payload.note.strip())
        c.validate(referee)
        referee.save()
    return 201, {"id": referee.pk}


@router.patch("/{tournament_id}/referees/{uuid:referee_id}", summary="Change a referee's time off, limit, note or (outside referees) name", operation_id="tournaments_referee_update")
def update_referee(request, tournament_id: uuid.UUID, referee_id: uuid.UUID, payload: PoolRefereePatch):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    referee = _referee(t, referee_id)
    sent = payload.dict(exclude_unset=True)
    if "external_name" in sent:
        if referee.member_id is not None:
            raise Invalid("A member's name is changed on their member record.", {"external_name": ["A member's name is changed on their member record."]})
        referee.external_name = (payload.external_name or "").strip()
    if "unavailable" in sent:
        referee.unavailable = _time_off(payload.unavailable or [])
    if "max_games_per_day" in sent:
        referee.max_games_per_day = payload.max_games_per_day
    if "fee" in sent:
        referee.fee = payload.fee
    if "note" in sent:
        referee.note = (payload.note or "").strip()
    c.validate(referee)
    with transaction.atomic():
        referee.save()
        if "external_name" in sent:
            referee.assignments.update(external_name=referee.external_name)
    return {"id": referee.pk}


@router.delete("/{tournament_id}/referees/{uuid:referee_id}", summary="Take a referee out of the pool, and off every game", operation_id="tournaments_referee_delete", response={204: None})
def delete_referee(request, tournament_id: uuid.UUID, referee_id: uuid.UUID):
    c.gate_operate(request)
    _referee(c.get_tournament(tournament_id), referee_id).delete()
    return 204, None


@router.post("/{tournament_id}/referees/generate", summary="Plan the referees of every game not yet started (hand-made choices stay)", operation_id="tournaments_referees_generate")
def generate(request, tournament_id: uuid.UUID):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    if not t.referee_pool.exists():
        raise Conflict("Add referees to the pool first.", "no_referees")
    games = svc.games_of(t)
    if not games:
        raise Conflict("Schedule the games first.", "no_games")
    if not any(g.match.status == Match.Status.SCHEDULED for g in games):
        raise Conflict("Every game has already started or finished, so there is nothing left to plan.", "no_open_games")
    return svc.generate(t)


@router.post("/{tournament_id}/referees/clear", summary="Remove every referee from the games not yet started", operation_id="tournaments_referees_clear")
def clear(request, tournament_id: uuid.UUID):
    c.gate_operate(request)
    return {"cleared_count": svc.clear(c.get_tournament(tournament_id))}


@router.put("/{tournament_id}/matches/{match_id}/referees", summary="Choose a game's referees by hand", operation_id="tournaments_match_referees")
def set_match_referees(request, tournament_id: uuid.UUID, match_id: uuid.UUID, payload: PoolMatchRefereesIn):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    match = c.get_or_404(Match.objects.select_related("stage"), pk=match_id, stage__tournament=t)
    ids = list(dict.fromkeys(payload.referee_ids))
    referees = list(t.referee_pool.select_related("member").filter(pk__in=ids))
    if len(referees) != len(ids):
        raise Invalid("Unknown referee.", {"referee_ids": ["Unknown referee."]})
    svc.set_match_referees(match, referees)
    return doc(t)


# --- printouts -------------------------------------------------------------------------------------------------------------


def _pdf(build, filename: str):
    try:
        data = build()
    except pdf_svc.PDFUnavailable:
        return HttpResponse('{"detail": "PDF rendering is not available.", "code": "pdf_unavailable"}', status=503, content_type="application/json")
    response = HttpResponse(data, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    return response


@router.get("/{tournament_id}/referees/pdf", summary="The referee planning of the whole tournament as a PDF", operation_id="tournaments_referees_pdf")
def planning_pdf(request, tournament_id: uuid.UUID):
    c.gate_view(request)
    t = c.get_tournament(tournament_id)
    return _pdf(lambda: pdf_svc.planning_pdf(request.tenant, t), f"{t.slug}-referees.pdf")


@router.get("/{tournament_id}/referees/pdf/personal", summary="Each referee's own planning, a page per referee (or one referee)", operation_id="tournaments_referees_personal_pdf")
def personal_pdf(request, tournament_id: uuid.UUID, referee_id: uuid.UUID | None = None):
    c.gate_view(request)
    t = c.get_tournament(tournament_id)
    referee = None if referee_id is None else _referee(t, referee_id)
    suffix = "referee-sheets" if referee is None else f"referee-{slugify(referee.display_name) or 'sheet'}"
    return _pdf(lambda: pdf_svc.personal_pdf(request.tenant, t, referee), f"{t.slug}-{suffix}.pdf")


@router.get("/{tournament_id}/schedule/pdf/bench", summary="Every game as a quick reference for the officials' bench (all fields, or one)", operation_id="tournaments_bench_pdf")
def bench_pdf(request, tournament_id: uuid.UUID, field_id: uuid.UUID | None = None):
    c.gate_view(request)
    t = c.get_tournament(tournament_id)
    chosen = None if field_id is None else c.get_field(t, field_id)
    suffix = "bench" if chosen is None else f"bench-{slugify(chosen.name) or 'field'}"
    return _pdf(lambda: pdf_svc.bench_pdf(request.tenant, t, chosen), f"{t.slug}-{suffix}.pdf")


@router.get("/{tournament_id}/schedule/pdf/poster", summary="The programme as a large poster to hang around the venue (A4 or A3)", operation_id="tournaments_poster_pdf")
def poster_pdf(request, tournament_id: uuid.UUID, size: Literal["a4", "a3"] = "a4"):
    c.gate_view(request)
    t = c.get_tournament(tournament_id)
    url = (base_url(request.tenant) or f"{request.scheme}://{request.get_host()}") + t.public_path
    return _pdf(lambda: pdf_svc.poster_pdf(request.tenant, t, size, url), f"{t.slug}-programme-{size}.pdf")


@router.put("/{tournament_id}/matches/{match_id}/referees/required", summary="Give a game its own number of referees (null follows the tournament)", operation_id="tournaments_match_referees_required")
def set_match_required(request, tournament_id: uuid.UUID, match_id: uuid.UUID, payload: PoolMatchRequiredIn):
    c.gate_operate(request)
    t = c.get_tournament(tournament_id)
    svc.set_required(c.get_or_404(Match.objects.select_related("stage"), pk=match_id, stage__tournament=t), payload.required)
    return doc(t)
