"""Flattening a game's timeline into GameStat rows, and summing them back up for a
team's analytics page (``team_analytics``) and a member's own numbers (``member_stats``).

``sync_game_stats`` is called from game_timeline.store whenever a timeline changed:
it replaces the game's rows wholesale, so a federation correcting an assist after
the final whistle just re-syncs. The timeline document (GAME_TIMELINE.md §2.2) is
ice hockey today; the rows it produces are generic (see GameStat), and the
aggregation below only knows stat-type slugs.
"""

import unicodedata
from collections import defaultdict

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from events.models import Event, GameStat, GameTimeline, Season
from events.services import rbihf_standings
from events.services.strength_check import STRENGTH_LABELS, strength_conflicts
from teams.models import TeamMembership

GOAL, ASSIST, PIM = GameStat.StatType.GOAL, GameStat.StatType.ASSIST, GameStat.StatType.PENALTY_MINUTES
SHOT, PP_OPPORTUNITY, CONCEDED = GameStat.StatType.SHOT, GameStat.StatType.POWER_PLAY_OPPORTUNITY, GameStat.StatType.GOAL_CONCEDED
GOALIE_SECONDS = GameStat.StatType.GOALIE_SECONDS
APPEARANCE = GameStat.StatType.APPEARANCE
#: GameStat.value is a PositiveSmallIntegerField.
_MAX_STAT_VALUE = 32767
#: Penalty kinds that put the other side on a power play (a major or misconduct isn't counted when the source says so).
POWER_PLAY_KINDS = ("minor", "bench_minor", "double_minor", "major", "")
POWER_PLAY = ("PP1", "PP2")


def analytics_supported(club, features=None) -> bool:
    """Whether team analytics are available to ``club``: the sport must support them (the timeline stats are ice hockey
    only today: a sport called "...hockey..." by name or slug) AND the club needs the ``analytics`` feature. ``features``
    is an ``Entitlements`` (e.g. ``request.features``); without it they are resolved for the club."""
    sport = getattr(club, "sport", None) if club is not None else None
    if sport is None or not ("hockey" in (sport.slug or "").lower() or "hockey" in (sport.name or "").lower()):
        return False
    from .competitions import entitlements_for

    entitlements = entitlements_for(features if features is not None else club)
    return bool(entitlements is not None and entitlements.has("analytics"))


def _tokens(name: str) -> frozenset:
    """Lower-cased, accent-free words of a name, so "Kowalski, Jan" matches "Jan Kowalski"."""
    folded = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return frozenset(word for word in folded.replace(",", " ").replace(".", " ").split() if word)


class _Roster:
    """The team's season roster, to match a timeline person to a Member from the jersey number
    and the name together: the number picks the player when exactly one wears it and the name
    doesn't contradict it; otherwise the name decides (the same words, or one name containing
    the other, e.g. "Jan Kowalski" / "Jan van Kowalski"), so a changed number still matches."""

    def __init__(self, team, season):
        memberships = TeamMembership.objects.filter(team=team, season=season).select_related("member") if season is not None else []
        by_number = defaultdict(list)
        self.names = {}
        for membership in memberships:
            member_id = membership.member_id
            if membership.jersey_number is not None:
                by_number[membership.jersey_number].append(member_id)
            self.names[member_id] = _tokens(membership.member.get_full_name())
        self.by_number = {number: ids[0] for number, ids in by_number.items() if len(ids) == 1}

    def _by_name(self, tokens) -> int | None:
        exact = [member_id for member_id, words in self.names.items() if words == tokens]
        if len(exact) == 1:
            return exact[0]
        # A name that contains / is contained in a roster name, with at least a first and last word in common.
        partial = [member_id for member_id, words in self.names.items() if len(words & tokens) >= 2 and (words <= tokens or tokens <= words)]
        return partial[0] if len(partial) == 1 else None

    def match(self, person) -> int | None:
        person = person or {}
        tokens = _tokens(person.get("name", ""))
        by_name = self._by_name(tokens) if tokens else None
        by_number = self.by_number.get(person.get("number"))
        if by_number is not None and (not tokens or self.names[by_number] & tokens):
            return by_number
        return by_name


def event_season(event):
    """The event's own season, else the one its start date falls in (Event.season is "explicit, else derived")."""
    return event.season or Season.covering(None, timezone.localtime(event.start).date())


def _rows_for(event, team, document, roster, overrides=None) -> list[GameStat]:
    our_side = "home" if event.is_home_game else "away"
    overrides = overrides or {}
    conflicts = strength_conflicts(document, overrides)
    season_id = getattr(event_season(event), "pk", None)
    rows = []

    def add(item, stat_type, person, *, value=1, slot="", meta=None, ours=None):
        ours = item.get("side") == our_side if ours is None else ours
        person = person or {}
        rows.append(
            GameStat(
                event=event,
                team=team,
                season_id=season_id,
                stat_type=stat_type,
                value=value,
                is_ours=ours,
                member_id=roster.match(person) if ours else None,
                player_name=person.get("name", "") or "",
                player_number=person.get("number"),
                period=str(item.get("period") or ""),
                game_seconds=item.get("seconds"),
                source_key=f"{item['id']}{slot}",
                meta=meta or {},
            )
        )

    # Who dressed (the source's line-up tables): one row per matched player, so a game played without a goal, penalty or
    # save still counts as a game played.
    for entry in (document.get("lineups") or {}).get(our_side) or []:
        add({"id": f"lineup:{our_side}:{entry.get('license') or entry.get('number') or entry.get('name')}", "side": our_side}, APPEARANCE, {"name": entry.get("name"), "number": entry.get("number")},
            meta={"pos": entry.get("pos") or "", "license": entry.get("license") or ""}, ours=True)

    goalie = None  # who is in our net right now, as far as the timeline says
    goalie_since = 0
    goalie_stints = 0
    # The game's length on the timeline's clock: the last period end, else the last thing that happened.
    period_ends = [item["seconds"] for item in document.get("events", []) if item.get("type") == "period_end" and item.get("seconds") is not None]
    game_end = max(period_ends, default=max((item["seconds"] for item in document.get("events", []) if item.get("seconds") is not None), default=0))

    def close_stint(at):
        """Books the time our current goalie has been in net since he came in."""
        nonlocal goalie_stints
        duration = min(max(at - goalie_since, 0), _MAX_STAT_VALUE)
        if goalie and duration:
            add({"id": f"goalie_time:{our_side}:{goalie_stints}", "side": our_side, "seconds": goalie_since}, GOALIE_SECONDS, goalie, value=duration, ours=True)
            goalie_stints += 1

    opportunities = {"home": 0, "away": 0}
    for item in document.get("events", []):
        side = item.get("side")
        if not side:
            continue
        if item["type"] == "goalie_change" and side == our_side:
            change = item.get("goalie_change") or {}
            now = item.get("seconds") or 0
            close_stint(now)
            goalie = change.get("player") if change.get("action") == "in" else None
            goalie_since = now
        elif item["type"] == "goal":
            goal = item.get("goal") or {}
            meta = {"strength": overrides.get(item["id"]) or goal.get("strength") or "", "empty_net": bool(goal.get("empty_net")), "penalty_shot": bool(goal.get("penalty_shot")), "game_winning": bool(goal.get("game_winning"))}
            if item["id"] in overrides:
                meta["strength_source"] = goal.get("strength") or ""
            if conflict := conflicts.get(item["id"]):  # the recorded strength disagrees with the penalties (see strength_check)
                meta["strength_suspect"] = conflict["expected"]
                meta["strength_penalties"] = [{**penalty, "ours": penalty["side"] == our_side} for penalty in conflict["penalties"]]
            add(item, GOAL, goal.get("scorer"), meta=meta)
            for index, assist in enumerate(goal.get("assists") or []):
                add(item, ASSIST, assist, slot=f"#a{index}")
            if side != our_side and goalie and not goal.get("empty_net"):
                add(item, CONCEDED, goalie, slot="#c", ours=True)
        elif item["type"] == "penalty":
            penalty = item.get("penalty") or {}
            if penalty.get("minutes"):
                add(item, PIM, penalty.get("player"), value=penalty["minutes"], meta={"code": penalty.get("code") or "", "description": penalty.get("description") or "", "kind": penalty.get("kind") or ""})
                if (penalty.get("kind") or "") in POWER_PLAY_KINDS:
                    opportunities["away" if side == "home" else "home"] += 1

    close_stint(game_end)

    # A source that only gives goalie totals (IJNL, entered after the game: who played and what they conceded) and no goalie
    # changes attributes the goals conceded from those.
    if not any(row.stat_type in (CONCEDED, GOALIE_SECONDS) for row in rows):
        for index, goalie in enumerate((document.get("goalies") or {}).get(our_side) or []):
            add({"id": f"goalies:{our_side}:{index}", "side": our_side}, CONCEDED, goalie.get("player"), value=goalie.get("against") or 0, meta={"seconds_played": goalie.get("seconds")}, ours=True)
            if goalie.get("seconds"):
                add({"id": f"goalies:{our_side}:{index}", "side": our_side}, GOALIE_SECONDS, goalie.get("player"), value=min(goalie["seconds"], _MAX_STAT_VALUE), ours=True)

    # Team totals the source gives (hockeydata): shots, and the power plays it counted. Without
    # them, a power play is counted from the other side's penalties above.
    stats = document.get("team_stats") or {}
    for side in ("home", "away"):
        ours = side == our_side
        totals = stats.get(side) or {}
        item = {"id": f"team_stats:{side}", "side": side}
        if totals.get("shots_on_goal") is not None:
            add(item, SHOT, None, value=totals["shots_on_goal"], ours=ours)
        count = totals.get("pp_opportunities")
        count = opportunities[side] if count is None else count
        if count:
            add(item, PP_OPPORTUNITY, None, value=count, ours=ours)
    return rows


def _expected_rows(event: Event, document: dict) -> list[GameStat]:
    """The rows ``document`` should produce, one set per team of the club playing the game."""
    overrides = GameTimeline.objects.filter(event=event).values_list("strength_overrides", flat=True).first() or {}
    rows = []
    for team in event.teams.all():
        rows.extend(_rows_for(event, team, document, _Roster(team, event_season(event)), overrides))
    return rows


def _fingerprint(rows) -> set:
    return {(row.team_id, row.stat_type, row.source_key, row.value, row.is_ours, row.member_id, row.player_name, row.player_number, row.period, row.game_seconds, str(sorted(row.meta.items()))) for row in rows}


def sync_game_stats(event: Event, document: dict) -> int:
    """Replaces ``event``'s GameStat rows from the timeline ``document``; returns how
    many rows were written."""
    rows = _expected_rows(event, document)
    with transaction.atomic():
        GameStat.objects.filter(event=event).delete()
        GameStat.objects.bulk_create(rows)
    return len(rows)


def stats_out_of_sync(event: Event, document: dict) -> bool:
    """Whether ``event``'s rows differ from what ``document`` (and the current roster) would produce."""
    return _fingerprint(_expected_rows(event, document)) != _fingerprint(GameStat.objects.filter(event=event))


def ensure_game_stats(event: Event, document: dict) -> bool:
    """Re-syncs ``event``'s rows only when they no longer match what ``document`` (and the
    current roster) would produce -- missing for a game stored before stats existed, or
    stale after a roster fix. Returns whether anything was rewritten. This is what keeps the
    nightly settle (and the rebuild_game_stats command) in agreement with the stored timeline."""
    if not stats_out_of_sync(event, document):
        return False
    sync_game_stats(event, document)
    return True


# ---- aggregation ---------------------------------------------------------------------------

#: Players listed per leaderboard.
LEADERS = 5


def competition_name(game):
    """What the analytics filter calls a game's competition: its label, else the competition itself."""
    return game.competition_label or game.competition


def played_games(team, season, friendlies=True):
    """The team's finished games with a score; ``friendlies=False`` leaves the friendly games out."""
    # Event.season is "explicit, else derived from the start date" (events/models.py), so a game with no stored season still belongs to the season its date falls in.
    in_season = Q(season=season) | Q(season__isnull=True, start__date__gte=season.start_date, start__date__lte=season.end_date)
    games = Event.objects.filter(in_season, teams=team, kind=Event.EventKind.GAME, cancelled=False, is_live=False, score_for__isnull=False, score_against__isnull=False)
    if not friendlies:
        games = games.filter(is_friendly=False)
    return list(games.select_related("opponent", "location").order_by("start"))


def _leaderboard(stats, *types, limit=LEADERS):
    """Our players ranked by the summed ``value`` of ``types``: [{name, number, member_id, total, pct}], ``pct`` being the share of the top total (for a bar)."""
    totals = defaultdict(lambda: {"total": 0, "name": "", "number": None, "member_id": None, "member": None, "goals": 0, "seconds": 0})
    # The same name under a different jersey number is the same player (a number change, or a typo in the source), so rows
    # group by member, else by name -- an unmatched row whose name is a matched member's joins that member.
    member_by_name = {_tokens(stat.player_name): stat.member for stat in stats if stat.member_id and stat.player_name}
    for stat in stats:
        if not stat.is_ours or stat.stat_type not in types:
            continue
        name_key = _tokens(stat.player_name)
        member = stat.member if stat.member_id else member_by_name.get(name_key)
        key = member.pk if member else name_key or stat.player_number
        entry = totals[key]
        if stat.stat_type == GOALIE_SECONDS:  # time in net rides along; it isn't part of the ranking total
            entry["seconds"] += stat.value
        else:
            entry["total"] += stat.value
        entry["goals"] += stat.value if stat.stat_type == GOAL else 0
        entry["member_id"] = member.pk if member else None
        entry["member"] = member
        entry["number"] = stat.player_number
        entry["name"] = member.get_full_name() if member else stat.player_name
    ranked = sorted((entry for entry in totals.values() if entry["name"] or entry["number"] is not None), key=lambda entry: (-entry["total"], -entry["goals"], entry["name"]))
    ranked = ranked[:limit]
    top = ranked[0]["total"] if ranked else 0
    for entry in ranked:
        entry["initials"] = "".join(part[0] for part in entry["name"].split()[:2]).upper()
        entry["pct"] = round(100 * entry["total"] / top) if top else 0
    return ranked


def _percent(numerator, denominator):
    return round(100 * numerator / denominator, 1) if denominator else None


#: Game-clock buckets for the "when are goals scored" table, in minutes (regulation is 60).
MINUTE_BUCKETS = tuple((start, start + 5) for start in range(0, 60, 5))


#: The game filters the analytics page offers (its ``?games=`` values).
SCOPES = ("all", "home", "away", "last5")


def _in_scope(games, scope):
    if scope == "home":
        return [game for game in games if game.is_home_game]
    if scope == "away":
        return [game for game in games if not game.is_home_game]
    if scope == "last5":
        return games[-5:]
    return games


def _scaled(rows, *keys):
    """Add a ``<key>_pct`` (0-100, against the largest value across ``keys``) to each row, for drawing bars."""
    top = max((row[key] or 0 for row in rows for key in keys), default=0)
    for row in rows:
        for key in keys:
            row[f"{key}_pct"] = round(100 * (row[key] or 0) / top) if top else 0
    return rows


def _trend(games):
    """The running goal difference after each game, as points in a 0-100 box (y grows downwards) for an SVG sparkline."""
    values, running = [0], 0
    for game in games:
        running += game.score_for - game.score_against
        values.append(running)
    low, high = min(values), max(values)
    span = (high - low) or 1
    steps = len(values) - 1 or 1
    points = [{"x": round(100 * index / steps, 2), "y": round(14 + 72 * (high - value) / span, 2), "value": value, "game": games[index - 1] if index else None} for index, value in enumerate(values)]
    zero_y = round(14 + 72 * high / span, 2)
    line = " ".join(f"{point['x']},{point['y']}" for point in points)
    return {"points": points, "line": line, "area": f"{line} {points[-1]['x']},{zero_y} 0,{zero_y}", "zero_y": zero_y, "last": values[-1] - values[-2] if len(values) > 1 else 0}


def _opponents(games):
    """Per opponent: games, W-D-L and goals, best-played first."""
    table = {}
    for game in games:
        name = game.opponent.name if game.opponent_id else ""
        row = table.setdefault(name, {"name": name, "games": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0})
        row["games"] += 1
        row["won" if game.score_for > game.score_against else "lost" if game.score_for < game.score_against else "drawn"] += 1
        row["gf"] += game.score_for
        row["ga"] += game.score_against
    return sorted(table.values(), key=lambda row: (-row["games"], row["name"]))


def _clock(seconds):
    return f"{seconds // 60:02d}:{seconds % 60:02d}" if seconds is not None else ""


def strength_warnings(stats, games) -> list[dict]:
    """The goals in ``stats`` whose strength conflicts with their game's penalties (meta ``strength_suspect``, set when
    the rows were synced -- see strength_check), oldest game first. ``recorded`` / ``expected`` are strengths, ``*_label`` how they read."""
    by_pk = {game.pk: game for game in games}
    warnings = []
    for stat in stats:
        expected = stat.meta.get("strength_suspect")
        if stat.stat_type != GOAL or not expected or stat.event_id not in by_pk:
            continue
        recorded = stat.meta.get("strength") or "EQ"
        warnings.append(
            {
                "event": by_pk[stat.event_id],
                "goal": stat.source_key,
                "ours": stat.is_ours,
                "player": f"#{stat.player_number} {stat.player_name}".strip() if stat.player_number is not None else stat.player_name,
                "period": stat.period,
                "time": _clock(stat.game_seconds),
                "recorded": recorded,
                "recorded_label": STRENGTH_LABELS.get(recorded, recorded),
                "keep": recorded if recorded in STRENGTH_LABELS else "EQ",  # what "keep as recorded" stores (a source's own exotic code reads as even strength)
                "expected": expected,
                "expected_label": STRENGTH_LABELS[expected],
                "penalties": stat.meta.get("strength_penalties") or [],
            }
        )
    return sorted(warnings, key=lambda row: (row["event"].start, row["event"].pk, row["period"], row["time"]))


DEFAULT_POINTS = {"win": 3, "draw": 1, "loss": 0}


def points_rules(team, season) -> dict:
    """What a game is worth in the table, from the standings stored with the team's league imports: ``{competition label: {"win", "draw", "loss"}}``
    (a U16 league may give 2 for a win, an adult one 3). A competition with no stored standings is not in it."""
    rules = {}
    for standing in rbihf_standings.standings_for(team, season):
        label, text = standing.get("competition_label") or standing.get("competition"), standing.get("points_rule")
        if label and text and label not in rules:
            rule = rbihf_standings.parse_points_rule(text)
            rules[label] = {"win": rule.win, "draw": rule.draw, "loss": rule.loss}
    return rules


def team_analytics(team, season, scope="all", friendlies=True, competition="") -> dict:
    """Everything the team analytics page shows for ``team`` in ``season``, narrowed to ``scope`` (one of SCOPES),
    to one ``competition`` (a name from the returned ``competitions``) and, unless ``friendlies``, without friendly games."""
    all_games = played_games(team, season, friendlies)
    competitions = sorted({name for game in all_games if (name := competition_name(game))})
    if competition:
        all_games = [game for game in all_games if competition_name(game) == competition]
    games = _in_scope(all_games, scope)
    stats = list(GameStat.objects.filter(team=team, event__in=[game.pk for game in games]).select_related("member"))

    # Points in the table: each game by the rule of its own competition, else the team's only known rule, else 3 / 1 / 0.
    rules = points_rules(team, season)
    distinct = {tuple(rule.items()) for rule in rules.values()}
    fallback_rule = dict(next(iter(distinct))) if len(distinct) == 1 else DEFAULT_POINTS
    table_points, used_rules = 0, set()
    record = {"won": 0, "drawn": 0, "lost": 0}
    split = {side: {"games": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0} for side in ("home", "away")}
    form, game_bars, clean_sheets = [], [], 0
    for game in games:
        result = "won" if game.score_for > game.score_against else "lost" if game.score_for < game.score_against else "drawn"
        record[result] += 1
        rule = rules.get(competition_name(game)) or fallback_rule
        table_points += rule[{"won": "win", "drawn": "draw", "lost": "loss"}[result]]
        used_rules.add(tuple(rule.items()))
        form.append({"result": result[0].upper(), "event": game})
        game_bars.append({"event": game, "result": result[0].upper(), "for": game.score_for, "against": game.score_against})
        clean_sheets += game.score_against == 0
        where = split["home" if game.is_home_game else "away"]
        where["games"] += 1
        where[result] += 1
        where["gf"] += game.score_for
        where["ga"] += game.score_against
    goals_for = sum(game.score_for for game in games)
    goals_against = sum(game.score_against for game in games)
    played = len(games)
    for where in split.values():
        where["diff"] = where["gf"] - where["ga"]
        where["avg_for"] = round(where["gf"] / where["games"], 1) if where["games"] else None
        where["avg_against"] = round(where["ga"] / where["games"], 1) if where["games"] else None
        where["share_for"] = round(100 * where["gf"] / (where["gf"] + where["ga"])) if where["gf"] + where["ga"] else 50

    def total(stat_type, ours, **meta):
        return sum(stat.value for stat in stats if stat.stat_type == stat_type and stat.is_ours is ours and all(stat.meta.get(k) in v if isinstance(v, tuple) else stat.meta.get(k) == v for k, v in meta.items()))

    periods = defaultdict(lambda: {"for": 0, "against": 0})
    for stat in stats:
        if stat.stat_type == GOAL and stat.period:
            periods[stat.period]["for" if stat.is_ours else "against"] += stat.value

    # Shots, only for the games whose source reports them -- the save/shooting percentages are
    # taken over those games alone, so a game without shot data can't skew them.
    shot_game_ids = {stat.event_id for stat in stats if stat.stat_type == SHOT}
    shots_for = sum(stat.value for stat in stats if stat.stat_type == SHOT and stat.is_ours)
    shots_against = sum(stat.value for stat in stats if stat.stat_type == SHOT and not stat.is_ours)
    shot_games = [game for game in games if game.pk in shot_game_ids]
    shot_goals_for, shot_goals_against = sum(game.score_for for game in shot_games), sum(game.score_against for game in shot_games)

    minutes = [{"label": f"{start}-{end}", "for": 0, "against": 0} for start, end in MINUTE_BUCKETS]
    overtime = {"label": "60+", "for": 0, "against": 0}
    for stat in stats:
        if stat.stat_type == GOAL and stat.game_seconds is not None:
            bucket = next((row for row, (start, end) in zip(minutes, MINUTE_BUCKETS, strict=True) if start * 60 <= stat.game_seconds < end * 60), overtime)
            bucket["for" if stat.is_ours else "against"] += stat.value
    if overtime["for"] or overtime["against"]:
        minutes.append(overtime)

    period_rows = _scaled([{"label": label, **value} for label, value in sorted(periods.items())], "for", "against")
    _scaled(minutes, "for", "against")
    busiest = max(minutes, key=lambda row: row["for"] + row["against"])
    busiest = busiest if busiest["for"] + busiest["against"] else None

    # A game with a game sheet and no penalty row had no penalties: it counts as 0 minutes, not as "no data" (that is only a game without a sheet).
    sheet_ids = {stat.event_id for stat in stats}
    per_game_pim = defaultdict(lambda: {"for": 0, "against": 0})
    for stat in stats:
        if stat.stat_type == PIM:
            per_game_pim[stat.event_id]["for" if stat.is_ours else "against"] += stat.value
    # Per game, for the progress charts: our game misconducts (leaving the rest), and the power plays / penalty kills with their goals.
    per_game = defaultdict(lambda: {"gm": 0, "pp_goals": 0, "pp_opps": 0, "pk_goals_against": 0, "pk_opps": 0})
    for stat in stats:
        row = per_game[stat.event_id]
        if stat.stat_type == PIM and stat.is_ours and stat.meta.get("kind") == "game_misconduct":
            row["gm"] += stat.value
        elif stat.stat_type == GOAL and stat.meta.get("strength") in POWER_PLAY:
            row["pp_goals" if stat.is_ours else "pk_goals_against"] += stat.value
        elif stat.stat_type == PP_OPPORTUNITY:
            row["pp_opps" if stat.is_ours else "pk_opps"] += stat.value
    game_rows = [
        {
            "event": game,
            "result": bar["result"],
            "for": game.score_for,
            "against": game.score_against,
            "pim_for": per_game_pim[game.pk]["for"] if game.pk in sheet_ids else None,
            "pim_against": per_game_pim[game.pk]["against"] if game.pk in sheet_ids else None,
            "pim_for_excl": per_game_pim[game.pk]["for"] - per_game[game.pk]["gm"] if game.pk in sheet_ids else None,
            "pp_goals": per_game[game.pk]["pp_goals"] if game.pk in per_game else None,
            "pp_opportunities": per_game[game.pk]["pp_opps"] if game.pk in per_game else None,
            "pk_goals_against": per_game[game.pk]["pk_goals_against"] if game.pk in per_game else None,
            "pk_opportunities": per_game[game.pk]["pk_opps"] if game.pk in per_game else None,
        }
        for game, bar in zip(reversed(games), reversed(game_bars), strict=True)
    ]
    busiest_game = max((row["for"] + row["against"] for row in game_rows), default=0)
    for row in game_rows:  # a common scale, so the results table's goal bars compare across games
        row["total_pct"] = round(100 * (row["for"] + row["against"]) / busiest_game) if busiest_game else 0
    _scaled(game_rows, "pim_for", "pim_against")
    _scaled(game_bars, "for", "against")

    pim_for, pim_against = total(PIM, True), total(PIM, False)
    game_misconduct_minutes = total(PIM, True, kind="game_misconduct")
    pp_goals_for, pp_goals_against = total(GOAL, True, strength=POWER_PLAY), total(GOAL, False, strength=POWER_PLAY)
    points = _leaderboard(stats, GOAL, ASSIST)
    goalies = _leaderboard(stats, CONCEDED, GOALIE_SECONDS, limit=None)
    for goalie in goalies:  # time in net, and goals against per 60 minutes of it, when the timeline says how long he played
        goalie["minutes"] = round(goalie["seconds"] / 60) if goalie["seconds"] else None
        goalie["gaa"] = round(goalie["total"] * 3600 / goalie["seconds"], 2) if goalie["seconds"] else None
    goalies_total = sum(row["total"] for row in goalies)
    return {
        "competitions": competitions,
        "games": played,
        "timeline_games": len(sheet_ids),
        "record": record,
        "points_table": table_points,
        "points_rule": dict(next(iter(used_rules))) if len(used_rules) == 1 else (None if used_rules else fallback_rule),  # None: the games in view follow different rules
        "goals_for": goals_for,
        "goals_against": goals_against,
        "goal_difference": goals_for - goals_against,
        "avg_for": round(goals_for / played, 2) if played else None,
        "avg_against": round(goals_against / played, 2) if played else None,
        "clean_sheets": clean_sheets,
        "form": form[-5:],
        "split": split,
        "pim_for": pim_for,
        "pim_against": pim_against,
        "avg_pim": round(pim_for / len(sheet_ids), 1) if sheet_ids else None,  # per game with a sheet: the minutes only cover those
        # Our game misconducts (20 min each) skew the per-game average, so it's also given without them -- None when there are none.
        "game_misconduct_minutes": game_misconduct_minutes,
        "avg_pim_excl_game_misconducts": round((pim_for - game_misconduct_minutes) / len(sheet_ids), 1) if sheet_ids and game_misconduct_minutes else None,
        "pp_goals_for": pp_goals_for,
        "pp_goals_against": pp_goals_against,
        "strength_warnings": strength_warnings(stats, games),
        "game_winning_goals": total(GOAL, True, game_winning=True),
        "empty_net_goals": total(GOAL, True, empty_net=True),
        "periods": period_rows,
        "top_scorers": _leaderboard(stats, GOAL),
        "top_assists": _leaderboard(stats, ASSIST),
        "top_points": points,
        "top_offenders": _leaderboard(stats, PIM),
        "shots_for": shots_for if shot_games else None,
        "shots_against": shots_against if shot_games else None,
        "shot_games": len(shot_games),
        "shooting_pct": _percent(shot_goals_for, shots_for),
        "save_pct": _percent(shots_against - shot_goals_against, shots_against),
        "pp_opportunities": total(PP_OPPORTUNITY, True),
        "pk_opportunities": total(PP_OPPORTUNITY, False),
        "pk_killed": total(PP_OPPORTUNITY, False) - pp_goals_against,
        "pp_pct": _percent(pp_goals_for, total(PP_OPPORTUNITY, True)),
        "pk_pct": _percent(total(PP_OPPORTUNITY, False) - pp_goals_against, total(PP_OPPORTUNITY, False)),
        "goal_minutes": minutes,
        "opponents": _opponents(games),
        "game_rows": game_rows,
        "goalies": goalies,
        "goalie_unattributed": max(goals_against - goalies_total, 0),
        "busiest_minutes": busiest,
        "game_bars": game_bars,
        "trend": _trend(games) if games else None,
    }


def member_stats(member, season=None) -> dict:
    """A member's own numbers from the matched GameStat rows (their side only), per team and in total, for ``season``
    (every season when None): ``{"games", "goals", "assists", "points", "penalty_minutes", "pp_goals",
    "game_winning_goals", "goalie": {"games", "conceded", "seconds", "minutes", "gaa"} | None, "teams": [...]}``,
    each ``teams`` row being the same counters for one team (``team``, ``season``) -- newest season first."""
    stats = GameStat.objects.filter(member=member, is_ours=True)
    if season is not None:
        stats = stats.filter(season=season)
    stats = list(stats.select_related("team", "season"))

    def counters(rows):
        goals = [row for row in rows if row.stat_type == GOAL]
        conceded = sum(row.value for row in rows if row.stat_type == CONCEDED)
        seconds = sum(row.value for row in rows if row.stat_type == GOALIE_SECONDS)
        goalie_games = len({row.event_id for row in rows if row.stat_type in (CONCEDED, GOALIE_SECONDS)})
        assists = sum(row.value for row in rows if row.stat_type == ASSIST)
        return {
            "games": len({row.event_id for row in rows}),
            "goals": sum(row.value for row in goals),
            "assists": assists,
            "points": sum(row.value for row in goals) + assists,
            "penalties": sum(1 for row in rows if row.stat_type == PIM),
            "penalty_minutes": sum(row.value for row in rows if row.stat_type == PIM),
            "pp_goals": sum(row.value for row in goals if row.meta.get("strength") in POWER_PLAY),
            "game_winning_goals": sum(row.value for row in goals if row.meta.get("game_winning")),
            "goalie": {"games": goalie_games, "conceded": conceded, "seconds": seconds, "minutes": round(seconds / 60) if seconds else None, "gaa": round(conceded * 3600 / seconds, 2) if seconds else None} if goalie_games else None,
        }

    per_team = defaultdict(list)
    for row in stats:
        per_team[(row.team_id, row.season_id)].append(row)
    teams = []
    for rows in per_team.values():
        teams.append({"team": rows[0].team, "season": rows[0].season, **counters(rows)})
    teams.sort(key=lambda row: (-(row["season"].start_date.toordinal() if row["season"] else 0), row["team"].name))
    return {**counters(stats), "teams": teams}


def team_leaders(team, season, limit=LEADERS) -> dict:
    """Just the leaderboards of ``team`` in ``season`` (all its played games): ``top_scorers``, ``top_assists``,
    ``top_points``, ``top_offenders`` (penalty minutes) and ``goalies`` -- cheaper than ``team_analytics`` for a card."""
    games = played_games(team, season)
    stats = list(GameStat.objects.filter(team=team, event__in=[game.pk for game in games]).select_related("member"))
    goalies = _leaderboard(stats, CONCEDED, GOALIE_SECONDS, limit=None)
    for goalie in goalies:
        goalie["minutes"] = round(goalie["seconds"] / 60) if goalie["seconds"] else None
        goalie["gaa"] = round(goalie["total"] * 3600 / goalie["seconds"], 2) if goalie["seconds"] else None
    return {
        "top_scorers": _leaderboard(stats, GOAL, limit=limit),
        "top_assists": _leaderboard(stats, ASSIST, limit=limit),
        "top_points": _leaderboard(stats, GOAL, ASSIST, limit=limit),
        "top_offenders": _leaderboard(stats, PIM, limit=limit),
        "goalies": goalies,
    }


# ---- manual corrections -------------------------------------------------------------------------------------------


def set_strength_override(actor, event, goal_id: str, strength: str) -> GameTimeline:
    """Fixes (or confirms) the strength of one goal the analytics flagged (``strength_warnings``): stored in
    ``GameTimeline.strength_overrides`` (which a re-fetch of the timeline leaves alone) and the game's stats are re-synced
    so the goal counts as ``strength`` and is no longer flagged. Allowed for whoever may manage the game's attendance
    (settings holders, managers of one of its teams)."""
    from events.services.strength_check import STRENGTHS
    from members.services import audit
    from members.services.access import can_manage_attendance
    from members.services.errors import Invalid, NotAllowed

    if not can_manage_attendance(actor, event):
        raise NotAllowed("You are not allowed to correct this game's statistics.")
    timeline = GameTimeline.objects.filter(event=event).first()
    if timeline is None:
        raise Invalid("This game has no timeline.", {"event": ["This game has no timeline."]})
    if strength not in STRENGTHS:
        raise Invalid("Unknown strength.", {"strength": [f"Pick one of {', '.join(STRENGTHS)}."]})
    if not any(item.get("id") == goal_id and item.get("type") == "goal" for item in (timeline.data or {}).get("events", [])):
        raise Invalid("No such goal in this game.", {"goal": ["No such goal in this game."]})
    previous = (timeline.strength_overrides or {}).get(goal_id)
    with transaction.atomic():
        timeline.strength_overrides = {**(timeline.strength_overrides or {}), goal_id: strength}
        timeline.save(update_fields=["strength_overrides", "modified"])
        sync_game_stats(event, timeline.data)
        audit.record(actor, "game.strength_override", target=event, changes={"goal": goal_id, "strength": [previous, strength]})
    return timeline


def clear_strength_override(actor, event, goal_id: str) -> GameTimeline:
    """Undoes ``set_strength_override`` for one goal: the source's own strength counts again (and may be flagged again)."""
    from members.services import audit
    from members.services.access import can_manage_attendance
    from members.services.errors import Invalid, NotAllowed

    if not can_manage_attendance(actor, event):
        raise NotAllowed("You are not allowed to correct this game's statistics.")
    timeline = GameTimeline.objects.filter(event=event).first()
    if timeline is None or goal_id not in (timeline.strength_overrides or {}):
        raise Invalid("This goal has no correction.", {"goal": ["This goal has no correction."]})
    with transaction.atomic():
        overrides = dict(timeline.strength_overrides)
        previous = overrides.pop(goal_id)
        timeline.strength_overrides = overrides
        timeline.save(update_fields=["strength_overrides", "modified"])
        sync_game_stats(event, timeline.data)
        audit.record(actor, "game.strength_override_cleared", target=event, changes={"goal": goal_id, "strength": [previous, None]})
    return timeline
