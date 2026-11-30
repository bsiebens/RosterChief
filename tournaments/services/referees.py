"""Referee planning of a tournament: which referees of the pool (``TournamentReferee``) do which game (``MatchReferee``).

A referee can take a game when they are not on another game at that time (with the tournament's turnaround in between), are not off,
are not playing themselves (a club member on the roster of a team that plays then), stay within the most games in a row before a break
and within their own limit per day. ``generate`` only ever assigns referees who meet all of that, so a game can stay short of referees;
a hand-made assignment (``set_match_referees``) is never refused for those reasons, ``overview`` reports them as warnings instead.

Generating again replaces the planning's own assignments on games not yet started and keeps the hand-made ones."""

import datetime
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from django.db import transaction
from django.utils import timezone

from ..models import Match, MatchReferee, TournamentReferee, TournamentRosterEntry
from .scheduling import _duration_of

#: How often the planning is tried with different tie-breaks. The attempt with the fewest open places wins, then the fairest spread of games,
#: then the most varied pairs of referees, then the fewest games in a row.
ATTEMPTS = 40
MAX_PER_MATCH = 10
#: At most this many rounds of trading places to vary the pairs.
MIX_PASSES = 20

OVERLAP = "overlap"
TURNAROUND = "turnaround"
UNAVAILABLE = "unavailable"
PLAYING = "playing"
CONSECUTIVE = "consecutive"
DAILY_MAX = "daily_max"


@dataclass(frozen=True)
class Game:
    match: Match
    start: datetime.datetime
    end: datetime.datetime

    @property
    def date(self) -> datetime.date:
        return self.start.date()


@dataclass(frozen=True)
class Rules:
    per_match: int
    max_consecutive: int
    break_time: datetime.timedelta
    turnaround: datetime.timedelta


@dataclass
class Person:
    referee: TournamentReferee
    off: list = field(default_factory=list)  # [(start, end)]
    playing: list = field(default_factory=list)  # [(start, end)] of the games their own team plays


def rules_of(tournament) -> Rules:
    return Rules(
        per_match=tournament.referees_per_match, max_consecutive=max(1, tournament.referee_max_consecutive),
        break_time=datetime.timedelta(minutes=tournament.referee_break_minutes), turnaround=datetime.timedelta(minutes=tournament.referee_turnaround_minutes),
    )  # fmt: skip


def required(game: Game, rules: Rules) -> int:
    """How many referees ``game`` needs: its own number when set, the tournament's otherwise."""
    own = game.match.referees_required
    return rules.per_match if own is None else own


def games_of(tournament) -> list[Game]:
    """Every game with a start time that is (or was) played, by start time and field."""
    fallback = datetime.timedelta(minutes=tournament.default_match_duration_minutes)
    matches = (
        Match.objects.filter(stage__tournament=tournament, scheduled_start__isnull=False)
        .exclude(status__in=[Match.Status.CANCELLED, Match.Status.WALKOVER])
        .select_related("stage", "group", "field", "home_team__team", "away_team__team", "home_source_match", "away_source_match", "home_source_group", "away_source_group")
    )  # fmt: skip
    games = []
    for match in matches:
        start = timezone.localtime(match.scheduled_start)
        games.append(Game(match, start, start + _duration_of(match, fallback)))
    games.sort(key=lambda g: (g.start, g.match.field.name if g.match.field_id else "", str(g.match.pk)))
    return games


def _window(row: dict) -> tuple[datetime.datetime, datetime.datetime]:
    day = datetime.date.fromisoformat(row["date"])
    tz = timezone.get_current_timezone()
    return tuple(datetime.datetime.combine(day, datetime.time.fromisoformat(row[key]), tzinfo=tz) for key in ("start", "end"))


def pool_of(tournament, games: list[Game]) -> list[Person]:
    referees = sorted(tournament.referee_pool.select_related("member"), key=lambda r: (r.display_name.casefold(), str(r.pk)))
    member_ids = [r.member_id for r in referees if r.member_id]
    teams_of = defaultdict(set)
    for member_id, team_id in TournamentRosterEntry.objects.filter(tournament_team__tournament=tournament, member_id__in=member_ids).values_list("member_id", "tournament_team_id"):
        teams_of[member_id].add(team_id)
    people = []
    for referee in referees:
        teams = teams_of.get(referee.member_id, set())
        playing = [(g.start, g.end) for g in games if g.match.home_team_id in teams or g.match.away_team_id in teams]
        people.append(Person(referee, [_window(row) for row in referee.unavailable], playing))
    return people


def _overlaps(a_start, a_end, b_start, b_end) -> bool:
    return a_start < b_end and b_start < a_end


def problems(person: Person, game: Game, others: list[Game], rules: Rules) -> list[str]:
    """Why ``person`` should not do ``game``, given the ``others`` they already do (``game`` itself may be among them)."""
    others = [g for g in others if g.match.pk != game.match.pk]
    found = []
    if any(_overlaps(game.start, game.end, g.start, g.end) for g in others):
        found.append(OVERLAP)
    elif any(max(game.start - g.end, g.start - game.end) < rules.turnaround for g in others):
        found.append(TURNAROUND)
    if any(_overlaps(game.start, game.end, start, end) for start, end in person.off):
        found.append(UNAVAILABLE)
    if any(_overlaps(game.start, game.end, start, end) for start, end in person.playing):
        found.append(PLAYING)
    if OVERLAP not in found and run_length(game, others, rules) > rules.max_consecutive:
        found.append(CONSECUTIVE)
    limit = person.referee.max_games_per_day
    if limit is not None and sum(1 for g in others if g.date == game.date) + 1 > limit:
        found.append(DAILY_MAX)
    return found


def run_length(game: Game, others: list[Game], rules: Rules) -> int:
    """How many games in a row (no break in between) the run containing ``game`` has."""
    timeline = sorted([*others, game], key=lambda g: (g.start, g.end))
    run: list[Game] = []
    run_end = None
    for g in timeline:
        if run and g.start - run_end >= rules.break_time:
            if any(x is game for x in run):
                break
            run = []
        run_end = g.end if not run else max(run_end, g.end)
        run.append(g)
    return len(run)


def assignments_of(tournament) -> list[MatchReferee]:
    return list(MatchReferee.objects.filter(match__stage__tournament=tournament).select_related("referee__member", "member").order_by("created", "pk"))


def _attempt(games: list[Game], people: list[Person], rules: Rules, kept: dict, open_games: list[Game], rng: random.Random | None):
    """One greedy pass over the open games, earliest first. Returns ``(picks, score)``; a lower score is better."""
    by_match = {g.match.pk: g for g in games}
    doing = {p.referee.pk: [by_match[m] for m, refs in kept.items() if p.referee.pk in refs and m in by_match] for p in people}
    picks, missing = [], 0
    # how often each two referees already share a game (those that stay as they are)
    together = Counter(frozenset(pair) for refs in kept.values() for pair in combinations(refs, 2))
    for game in open_games:
        taken = set(kept.get(game.match.pk, ()))
        need = required(game, rules) - len(kept.get(game.match.pk, ()))
        candidates = []
        for order, person in enumerate(people):
            pk = person.referee.pk
            if need <= 0 or pk in taken or problems(person, game, doing[pk], rules):
                continue
            today = sum(1 for g in doing[pk] if g.date == game.date)
            candidates.append(((len(doing[pk]), today, run_length(game, doing[pk], rules), rng.random() if rng else order), person))
        on_it = list(kept.get(game.match.pk, ()))
        while need > 0 and candidates:
            # the fewest games first, among those whoever was least often with the ones already on this game
            best = min(candidates, key=lambda c: (c[0][0], sum(together[frozenset((c[1].referee.pk, other))] for other in on_it), *c[0][1:]))
            candidates.remove(best)
            pk = best[1].referee.pk
            together.update(frozenset((pk, other)) for other in on_it)
            on_it.append(pk)
            doing[pk].append(game)
            picks.append((game, best[1].referee))
            need -= 1
        missing += max(need, 0)
    loads = [len(v) for v in doing.values()]
    in_a_row = sum(run_length(g, [o for o in own if o is not g], rules) - 1 for own in doing.values() for g in own)
    return picks, (missing, sum(n * n for n in loads), sum(n * n for n in together.values()), in_a_row)


def _mix(people: list[Person], rules: Rules, kept: dict, games: list[Game], picks: list) -> list:
    """Trade places between planned referees while that spreads the pairs further. Nobody's number of games changes and no rule is broken."""
    by_pk = {p.referee.pk: p for p in people}
    by_match = {g.match.pk: g for g in games}
    on = defaultdict(list)
    doing = defaultdict(list)
    for match_pk, refs in kept.items():
        on[match_pk] = list(refs)
        for pk in refs:
            if match_pk in by_match:
                doing[pk].append(by_match[match_pk])
    together = Counter(frozenset(pair) for refs in kept.values() for pair in combinations(refs, 2))
    for game, referee in picks:
        together.update(frozenset((referee.pk, other)) for other in on[game.match.pk])
        on[game.match.pk].append(referee.pk)
        doing[referee.pk].append(game)

    def can_take(pk, game, instead_of):
        return pk not in on[game.match.pk] and not problems(by_pk[pk], game, [g for g in doing[pk] if g is not instead_of], rules)

    picks = list(picks)
    for _ in range(MIX_PASSES):
        improved = False
        for i, j in combinations(range(len(picks)), 2):
            (g1, r1), (g2, r2) = picks[i], picks[j]
            if g1 is g2 or r1.pk == r2.pk:
                continue
            change = Counter()
            for game, out, new in ((g1, r1.pk, r2.pk), (g2, r2.pk, r1.pk)):
                for other in on[game.match.pk]:
                    if other != out:
                        change[frozenset((out, other))] -= 1
                        change[frozenset((new, other))] += 1
            # the change of the sum of squares
            if sum(n * (2 * together[pair] + n) for pair, n in change.items()) >= 0 or not (can_take(r2.pk, g1, g2) and can_take(r1.pk, g2, g1)):
                continue
            for game, out, new in ((g1, r1.pk, r2.pk), (g2, r2.pk, r1.pk)):
                on[game.match.pk][on[game.match.pk].index(out)] = new
                doing[out].remove(game)
                doing[new].append(game)
            together.update(change)
            picks[i], picks[j] = (g1, r2), (g2, r1)
            improved = True
        if not improved:
            break
    return picks


@transaction.atomic
def generate(tournament) -> dict:
    """Plan every game that has not started: replaces the planning's earlier assignments, keeps hand-made ones."""
    type(tournament).objects.select_for_update().get(pk=tournament.pk)  # one planning at a time
    MatchReferee.objects.filter(match__stage__tournament=tournament, match__status=Match.Status.SCHEDULED, auto_assigned=True).delete()
    games = games_of(tournament)
    people = pool_of(tournament, games)
    rules = rules_of(tournament)
    kept = defaultdict(list)
    pool_by_member = {p.referee.member_id: p.referee.pk for p in people if p.referee.member_id}
    for a in assignments_of(tournament):
        # one made outside the pool (the admin) still takes a place, and counts for that member's pool entry
        kept[a.match_id].append(a.referee_id or pool_by_member.get(a.member_id) or a.pk)
    open_games = [g for g in games if g.match.status == Match.Status.SCHEDULED]
    best = None
    for attempt in range(ATTEMPTS):
        result = _attempt(games, people, rules, kept, open_games, random.Random(attempt) if attempt else None)
        if best is None or result[1] < best[1]:
            best = result
    picks, score = best
    picks = _mix(people, rules, kept, games, picks)
    MatchReferee.objects.bulk_create([MatchReferee(match=game.match, referee=referee, member=referee.member, external_name=referee.external_name, auto_assigned=True) for game, referee in picks])
    return {"assigned_count": len(picks), "open_places": score[0]}


@transaction.atomic
def clear(tournament) -> int:
    """Remove every assignment, hand-made ones included, from the games that have not started."""
    deleted, _ = MatchReferee.objects.filter(match__stage__tournament=tournament, match__status=Match.Status.SCHEDULED).delete()
    return deleted


@transaction.atomic
def set_match_referees(match: Match, referees: list[TournamentReferee]) -> None:
    """Make ``referees`` the referees of ``match``. Those already on it stay as they were; new ones count as hand-made."""
    Match.objects.select_for_update().get(pk=match.pk)
    wanted = {r.pk: r for r in referees}
    present = set()
    for a in match.referees.all():
        if a.referee_id in wanted:
            present.add(a.referee_id)
        else:
            a.delete()
    MatchReferee.objects.bulk_create([MatchReferee(match=match, referee=r, member=r.member, external_name=r.external_name) for pk, r in wanted.items() if pk not in present])


def set_required(match: Match, number: int | None) -> None:
    """Give ``match`` its own number of referees, or ``None`` to follow the tournament again. Who is on it stays."""
    match.referees_required = number
    match.save(update_fields=["referees_required"])


@dataclass
class Slot:
    assignment: MatchReferee
    referee_id: object
    name: str
    problems: list


@dataclass
class Planned:
    game: Game
    slots: list
    missing: int
    blocked: dict  # pool referee id -> why they should not be added


@dataclass
class Plan:
    rules: Rules
    people: list
    games: list  # [Planned]
    doing: dict  # pool referee id -> [Game]


def plan_of(tournament, *, with_blocked: bool = False) -> Plan:
    """The planning as it stands: every game with its referees and the problems of each, and every referee's own games."""
    games = games_of(tournament)
    people = pool_of(tournament, games)
    rules = rules_of(tournament)
    by_pool = {p.referee.pk: p for p in people}
    by_match = defaultdict(list)
    for a in assignments_of(tournament):
        by_match[a.match_id].append(a)
    doing = {pk: [g for g in games if any(a.referee_id == pk for a in by_match[g.match.pk])] for pk in by_pool}
    planned = []
    for game in games:
        slots = [Slot(a, a.referee_id, a.display_name, problems(by_pool[a.referee_id], game, doing[a.referee_id], rules) if a.referee_id in by_pool else []) for a in by_match[game.match.pk]]
        slots.sort(key=lambda s: s.name.casefold())
        blocked = {}
        if with_blocked:
            on_it = {s.referee_id for s in slots}
            for pk, person in by_pool.items():
                if pk not in on_it and (why := problems(person, game, doing[pk], rules)):
                    blocked[pk] = why
        open_places = max(required(game, rules) - len(slots), 0) if game.match.status == Match.Status.SCHEDULED else 0
        planned.append(Planned(game, slots, open_places, blocked))
    return Plan(rules, people, planned, doing)
