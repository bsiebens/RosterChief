"""Tournament scheduling and table stages: seeding a knockout from a stage without groups, home and away games, and the head to head tie-breaker."""

import datetime

from django.utils import timezone

from api.tests_tournaments import TournamentApiCase
from tournaments.models import BreakRule, Match, ScheduleBlock, Tournament, TournamentDay, TournamentField, TournamentGroup, TournamentReferee, TournamentStage, TournamentTeam
from tournaments.services import referees
from tournaments.services.pdf import lunch_summary_days
from tournaments.services.scheduling import PX_PER_MINUTE, allocate_schedule, compute_standings, field_timeline, generate_stage_matches


class SeedFromTableStageTests(TournamentApiCase):
    def setUp(self):
        super().setUp()
        self.t = self.make()
        self.league = TournamentStage.objects.create(tournament=self.t, name="League", format=TournamentStage.Format.ROUND_ROBIN, sequence=1)
        self.final = TournamentStage.objects.create(tournament=self.t, name="Final", format=TournamentStage.Format.SINGLE_ELIM, sequence=2)
        self.teams = [self.foreign(self.t, n) for n in ("Ants", "Bees")]
        self.game = Match.objects.create(stage=self.league, home_team=self.teams[0], away_team=self.teams[1])

    def form(self):
        return self.as_("operate", "get", f"/{self.t.pk}/stages/{self.final.pk}/seed").json()

    def seed(self, source, ranks=(1, 2)):
        slots = [{"type": "group", "group_id": source, "rank": rank} for rank in ranks]
        return self.as_("operate", "post", f"/{self.t.pk}/stages/{self.final.pk}/seed", {"slots": slots})

    def test_the_stage_is_offered_and_fills_the_knockout_after_next_phase(self):
        (source,) = self.form()["groups"]
        self.assertEqual((source["name"], source["stage_id"]), ("League", str(self.league.pk)))
        self.assertFalse(TournamentGroup.objects.exists())  # looking makes nothing
        self.assertEqual(self.seed(source["id"]).status_code, 200)
        final = self.final.matches.get()
        self.assertEqual(final.home_display, "1st of League")
        self.assertEqual(TournamentGroup.objects.count(), 1)
        self.assertIsNone(Match.objects.get(pk=self.game.pk).group_id)
        self.assertEqual([g["name"] for g in self.form()["groups"]], ["League"])  # still listed once

        url = f"/{self.t.pk}/stages/{self.league.pk}/next-phase"
        self.assertEqual(self.as_("operate", "post", url, {}).status_code, 422)  # not played yet
        self.as_("operate", "post", f"/matches/{self.game.pk}/result", {"score_home": 0, "score_away": 3})
        scores = self.as_("operate", "get", f"/{self.t.pk}/scores").json()
        self.assertTrue(scores["stages"][0]["ready_for_next_phase"])
        self.assertEqual([r["team"]["name"] for r in self.as_("operate", "get", url).json()["groups"][0]["standings"]], ["Bees", "Ants"])
        self.assertEqual(self.as_("operate", "post", url, {}).status_code, 200)
        final.refresh_from_db()
        self.assertEqual((final.home_team, final.away_team), (self.teams[1], self.teams[0]))

    def test_teams_are_final_once_the_next_phase_has_started(self):
        self.seed(str(self.league.pk))
        self.as_("operate", "post", f"/matches/{self.game.pk}/result", {"score_home": 2, "score_away": 0})
        url = f"/{self.t.pk}/stages/{self.league.pk}/next-phase"
        self.as_("operate", "post", url, {})
        final = self.final.matches.get()
        self.assertFalse(self.as_("operate", "get", url).json()["locked"])
        self.as_("operate", "post", f"/matches/{final.pk}/start", {})
        self.assertTrue(self.as_("operate", "get", url).json()["locked"])
        group = TournamentGroup.objects.get()
        swapped = {"order": {str(group.pk): [str(self.teams[1].pk), str(self.teams[0].pk)]}}
        self.assertEqual(self.as_("operate", "post", url, swapped).status_code, 422)
        final.refresh_from_db()
        self.assertEqual((final.home_team, final.away_team), (self.teams[0], self.teams[1]))
        self.assertEqual(self.as_("operate", "post", url, {}).status_code, 200)  # the same order changes nothing

    def test_refused_seed_leaves_nothing(self):
        self.assertEqual(self.seed(str(self.league.pk), ranks=(1, 1)).status_code, 422)
        self.assertFalse(TournamentGroup.objects.exists())

    def test_renaming_follows_and_a_seeded_from_stage_keeps_its_format(self):
        self.seed(str(self.league.pk))
        url = f"/{self.t.pk}/stages/{self.league.pk}"
        self.assertEqual(self.as_("operate", "patch", url, {"name": "Pool"}).status_code, 200)
        self.assertEqual(self.final.matches.get().home_display, "1st of Pool")
        self.assertEqual(self.as_("operate", "patch", url, {"format": "groups", "num_groups": 2}).status_code, 409)

    def test_swiss_needs_all_its_rounds(self):
        self.league.format, self.league.config = TournamentStage.Format.SWISS, {"rounds": 2}
        self.league.save()
        self.seed(str(self.league.pk))
        self.as_("operate", "post", f"/matches/{self.game.pk}/result", {"score_home": 1, "score_away": 0})
        self.assertEqual(self.as_("operate", "post", f"/{self.t.pk}/stages/{self.league.pk}/next-phase", {}).status_code, 422)


class ReturnGameTests(TournamentApiCase):
    def setUp(self):
        super().setUp()
        self.t = self.make()
        self.teams = [self.foreign(self.t, n) for n in ("Ants", "Bees", "Cats", "Dogs")]

    def stage(self, **data):
        response = self.as_("operate", "post", f"/{self.t.pk}/stages", {"name": "League", "sequence": 1, "two_legged": True, **data})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["two_legged"], data["format"] != "custom")
        return TournamentStage.objects.get(pk=response.json()["id"])

    def generate(self, stage):
        response = self.as_("operate", "post", f"/{self.t.pk}/stages/{stage.pk}/generate-matches", {})
        self.assertEqual(response.status_code, 200, response.content)
        return [(m.home_team_id, m.away_team_id) for m in stage.matches.all()]

    def assert_home_and_away(self, games, pairings):
        self.assertEqual(len(games), 2 * pairings)
        self.assertEqual(len(set(games)), len(games))  # never the same way round twice
        self.assertTrue(all((away, home) in games for home, away in games))
        self.assertFalse(Match.objects.filter(leg_of__isnull=False).exists())  # separate games, nothing added up

    def test_round_robin(self):
        self.assert_home_and_away(self.generate(self.stage(format="round_robin")), 6)

    def test_groups(self):
        self.assert_home_and_away(self.generate(self.stage(format="groups", num_groups=2)), 2)

    def test_swiss_keeps_both_games_in_one_round(self):
        stage = self.stage(format="swiss", rounds=1)
        self.assert_home_and_away(self.generate(stage), 2)
        self.assertEqual({m.round_number for m in stage.matches.all()}, {1})

    def test_custom_has_no_return_games(self):
        self.stage(format="custom")

    def test_head_to_head_ignores_games_of_other_stages(self):
        ants, bees = self.teams[:2]
        league = TournamentStage.objects.create(tournament=self.t, name="League", format="round_robin", sequence=1, standings_config={"tiebreakers": [{"criterion": "head_to_head", "direction": "most"}]})
        final = TournamentStage.objects.create(tournament=self.t, name="Final", format="single_elim", sequence=2)
        cats, dogs = self.teams[2:]
        for home, away, score_home, score_away in ((ants, bees, 1, 0), (ants, cats, 0, 1), (bees, dogs, 1, 0)):
            Match.objects.create(stage=league, home_team=home, away_team=away, score_home=score_home, score_away=score_away, status="complete")
        for _ in range(2):  # the rematches go the other way
            Match.objects.create(stage=final, home_team=bees, away_team=ants, score_home=5, score_away=0, status="complete")
        order = [row["team"].pk for row in compute_standings(league)]
        self.assertLess(order.index(ants.pk), order.index(bees.pk))


class BoardPositionTests(TournamentApiCase):
    def test_the_first_game_of_a_day_sits_at_its_own_time(self):
        t = self.make()
        TournamentDay.objects.create(tournament=t, date=t.start_date, starts_at=datetime.time(9, 0), ends_at=datetime.time(18, 0))
        field = TournamentField.objects.create(tournament=t, name="Rink", availability=[{"date": t.start_date.isoformat(), "start": "09:00", "end": "18:00"}])
        stage = TournamentStage.objects.create(tournament=t, name="League", format="round_robin", sequence=1)
        start = timezone.make_aware(datetime.datetime.combine(t.start_date, datetime.time(10, 20)))
        Match.objects.create(stage=stage, field=field, scheduled_start=start)
        slots = field_timeline(t)[0]["days"][0]["slots"]
        self.assertEqual((slots[0]["type"], slots[0]["top_px"]), ("match", round(80 * PX_PER_MINUTE)))


class TwoPeriodScheduleTests(TournamentApiCase):
    def setup_stage(self):
        t = self.make()
        Tournament.objects.filter(pk=t.pk).update(default_gap_minutes=5, default_match_duration_minutes=20)
        t.refresh_from_db()
        TournamentField.objects.create(tournament=t, name="One", availability=[{"date": t.start_date.isoformat(), "start": "09:00", "end": "18:00"}])
        TournamentField.objects.create(tournament=t, name="Two", availability=[{"date": t.start_date.isoformat(), "start": "09:00", "end": "18:00"}])
        stage = TournamentStage.objects.create(tournament=t, name="KO", format="single_elim", sequence=1, config={"two_legged": True})
        generate_stage_matches(stage, entries=[TournamentTeam.objects.create(tournament=t, foreign_name=n, seed=i) for i, n in enumerate("ABCD", 1)])
        return t

    def assert_periods_back_to_back(self):
        for second in Match.objects.filter(leg_of__isnull=True):
            first = second.first_legs.get()
            self.assertEqual((second.field_id, second.scheduled_start - first.scheduled_start), (first.field_id, datetime.timedelta(minutes=25)))

    def test_both_periods_are_played_before_the_next_game(self):
        allocate_schedule(self.setup_stage(), match_duration=datetime.timedelta(minutes=20))
        self.assert_periods_back_to_back()

    def test_a_blackout_between_the_periods_moves_the_whole_game(self):
        t = self.setup_stage()
        BreakRule.objects.create(tournament=t, trigger_type=BreakRule.TriggerType.CLOCK_WINDOW, trigger_window_start=datetime.time(9, 20), trigger_window_end=datetime.time(10, 0))
        allocate_schedule(t, match_duration=datetime.timedelta(minutes=20))
        self.assert_periods_back_to_back()
        first = Match.objects.order_by("scheduled_start").first()
        self.assertEqual(timezone.localtime(first.scheduled_start).time(), datetime.time(10, 0))

    def test_referees_see_both_periods_as_one_game(self):
        t = self.setup_stage()
        allocate_schedule(t, match_duration=datetime.timedelta(minutes=20))
        Tournament.objects.filter(pk=t.pk).update(referees_per_match=1)
        t.refresh_from_db()
        for name in ("Ref A", "Ref B"):
            TournamentReferee.objects.create(tournament=t, external_name=name)
        result = referees.generate(t)
        plan = referees.plan_of(t)
        self.assertEqual((len(plan.games), result["assigned_count"]), (3, 3))  # two semi-finals and a final, not six periods
        for planned in plan.games:
            self.assertEqual((len(planned.slots), planned.game.minutes, planned.slots[0].problems), (1, 40, []))
            first, second = planned.game.matches
            self.assertEqual(first.referees.get().referee_id, second.referees.get().referee_id)
        second = plan.games[0].game.match
        referees.set_match_referees(second, list(t.referee_pool.all()))
        self.assertEqual([m.referees.count() for m in plan.games[0].game.matches], [2, 2])
        # once the first period is played the game has started: planning again leaves it alone
        Match.objects.filter(pk=plan.games[0].game.matches[0].pk).update(status=Match.Status.COMPLETE)
        referees.generate(t)
        referees.clear(t)
        self.assertEqual([m.referees.count() for m in plan.games[0].game.matches], [2, 2])


class CustomRankSlotTests(TournamentApiCase):
    def test_a_hand_made_game_takes_places_of_an_earlier_phase(self):
        t = self.make(status="in_progress")
        a, _b, c = [TournamentTeam.objects.create(tournament=t, foreign_name=n, seed=i) for i, n in enumerate("ABC", 1)]
        league = TournamentStage.objects.create(tournament=t, name="League", format="round_robin", sequence=1)
        finals = TournamentStage.objects.create(tournament=t, name="Finals", format="custom", sequence=2)
        generate_stage_matches(league)
        setup = self.as_("operate", "get", f"/{t.pk}/setup").json()["stages"]
        self.assertEqual(setup[1]["rank_sources"], [{"id": str(league.pk), "name": "League", "size": 3}])
        self.assertEqual((setup[0]["rank_sources"], setup[0]["feeds_ranks"]), ([], False))

        url = f"/{t.pk}/stages/{finals.pk}/matches"
        same = {"group_id": str(league.pk), "rank": 1}
        self.assertEqual(self.as_("operate", "post", url, {"home_source": same, "away_source": same}).status_code, 422)
        self.assertEqual(TournamentGroup.objects.count(), 0)  # a refused game leaves no placeholder behind
        r = self.as_("operate", "post", url, {"home_source": same, "away_source": {**same, "rank": 2}})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["home_display"], "1st of League")
        match, group = Match.objects.get(stage=finals), TournamentGroup.objects.get()
        self.assertTrue(self.as_("operate", "get", f"/{t.pk}/setup").json()["stages"][0]["feeds_ranks"])

        r = self.as_("operate", "patch", f"/matches/{match.pk}/teams", {"away_source": {"group_id": str(group.pk), "rank": 3}})
        self.assertEqual(r.status_code, 200, r.content)

        for game in league.matches.all():
            home_wins = game.home_team.seed < game.away_team.seed
            Match.objects.filter(pk=game.pk).update(status=Match.Status.COMPLETE, score_home=int(home_wins), score_away=int(not home_wins))
        r = self.as_("operate", "post", f"/{t.pk}/stages/{league.pk}/next-phase", {})
        self.assertEqual(r.status_code, 200, r.content)
        match.refresh_from_db()
        self.assertEqual((match.home_team_id, match.away_team_id), (a.pk, c.pk))


class LunchSummaryTimeTests(TournamentApiCase):
    def test_the_summary_carries_each_teams_lunch_time(self):
        t = self.make(lunch_mode="mandatory")
        early, late, none = [TournamentTeam.objects.create(tournament=t, foreign_name=n, seed=i) for i, n in enumerate(("Zebras", "Ants", "Bees"), 1)]
        at = lambda hour: timezone.make_aware(datetime.datetime.combine(t.start_date, datetime.time(hour, 0)))  # noqa: E731
        for hour, team in ((13, late), (12, early)):
            block = ScheduleBlock.objects.create(tournament=t, title="Lunch", kind=ScheduleBlock.Kind.LUNCH, starts_at=at(hour), ends_at=at(hour + 1), lunch_start=at(hour), lunch_end=at(hour + 1))
            block.teams.add(team)
        rows = lunch_summary_days(t)[0]["team_counts"]
        self.assertEqual([row["team"].pk for row in rows], [early.pk, late.pk, none.pk])
        self.assertEqual([len(row["sittings"]) for row in rows], [1, 1, 0])
        data = self.as_("operate", "get", f"/{t.pk}/lunch-summary").json()
        self.assertTrue(data["days"][0]["teams"][0]["sittings"][0]["start"])


class PlacingGameTests(TournamentApiCase):
    """Custom-phase games in two periods, and games that decide a place in the final standings."""

    def setUp(self):
        super().setUp()
        self.t = self.make()
        self.finals = TournamentStage.objects.create(tournament=self.t, name="Finals", format=TournamentStage.Format.CUSTOM, sequence=1, config={"allow_draws": False, "penalty_shots": True})
        self.teams = [self.foreign(self.t, n) for n in ("Ants", "Bees", "Cats", "Dogs")]

    def add(self, home, away, **extra):
        body = {"home_team_id": str(self.teams[home].pk), "away_team_id": str(self.teams[away].pk), **extra}
        return self.as_("operate", "post", f"/{self.t.pk}/stages/{self.finals.pk}/matches", body)

    def score(self, match, home, away, **extra):
        return self.as_("operate", "post", f"/matches/{match.pk}/result", {"score_home": home, "score_away": away, **extra})

    def final_names(self):
        return [(r["rank"], r["team"]["name"]) for r in self.as_("operate", "get", f"/{self.t.pk}/standings").json()["final_standings"]]

    def test_two_periods_are_one_game_with_the_scores_added(self):
        response = self.add(0, 1, periods=2, decides_place=1)
        self.assertEqual(response.status_code, 201, response.content)
        second = self.finals.matches.get(leg_of__isnull=True)
        first = self.finals.matches.get(leg_of=second)
        self.assertEqual(self.score(first, 2, 2).status_code, 200)  # a level first period needs no shots
        self.assertEqual(self.score(second, 0, 0).status_code, 422)  # level over both does
        self.assertEqual(self.final_names(), [])
        self.assertEqual(self.score(second, 0, 1).status_code, 200)
        self.assertEqual(self.final_names(), [(1, "Bees"), (2, "Ants")])
        rows = {r["team"].display_name: r for r in compute_standings(self.finals)}
        self.assertEqual((rows["Bees"]["played"], rows["Bees"]["won"], rows["Bees"]["goals_for"], rows["Ants"]["lost"]), (1, 1, 3, 1))

    def test_every_place_comes_from_its_own_game(self):
        self.add(0, 1, decides_place=3)
        self.add(2, 3, decides_place=1)
        low, top = self.finals.matches.order_by("sequence")
        self.score(low, 5, 0)
        self.assertEqual(self.final_names(), [])  # not before every game is played
        self.score(top, 1, 4)
        self.assertEqual(self.final_names(), [(1, "Dogs"), (2, "Cats"), (3, "Ants"), (4, "Bees")])

    def test_a_deciding_game_cannot_end_level_even_where_draws_are_allowed(self):
        self.finals.config = {"allow_draws": True}
        self.finals.save()
        self.add(0, 1, decides_place=1)
        game = self.finals.matches.get()
        self.assertEqual(self.score(game, 1, 1).status_code, 422)
        self.assertEqual(self.score(game, 1, 1, penalty_home=2, penalty_away=1).status_code, 200)
        self.assertEqual(self.final_names(), [(1, "Ants"), (2, "Bees")])

    def test_places_cannot_overlap_and_need_a_custom_phase(self):
        self.add(0, 1, decides_place=3)
        for place in (2, 3, 4):
            self.assertEqual(self.add(2, 3, decides_place=place).status_code, 422, place)
        self.add(2, 3)
        other = self.finals.matches.get(decides_place__isnull=True)
        url = f"/matches/{other.pk}/place"
        self.assertEqual(self.as_("operate", "patch", url, {"decides_place": 4}).status_code, 422)
        self.assertEqual(self.as_("operate", "patch", url, {"decides_place": 1}).json()["decides_place"], 1)
        self.assertIsNone(self.as_("operate", "patch", url, {"decides_place": None}).json()["decides_place"])
        self.score(other, 1, 0, penalty_home=None)
        self.assertEqual(self.as_("operate", "patch", url, {"decides_place": 1}).status_code, 200)  # a played game can still be marked
        league = TournamentStage.objects.create(tournament=self.t, name="League", format=TournamentStage.Format.ROUND_ROBIN, sequence=2)
        game = Match.objects.create(stage=league, home_team=self.teams[0], away_team=self.teams[1])
        self.assertEqual(self.as_("operate", "patch", f"/matches/{game.pk}/place", {"decides_place": 7}).status_code, 422)

    def test_two_periods_start_back_to_back_and_only_custom_phases_offer_them(self):
        field = TournamentField.objects.create(tournament=self.t, name="Rink")
        day, _ = TournamentDay.objects.get_or_create(tournament=self.t, date=self.t.start_date, defaults={"starts_at": datetime.time(9), "ends_at": datetime.time(18)})
        start = timezone.make_aware(datetime.datetime.combine(day.date, day.starts_at))
        response = self.add(0, 1, periods=2, field_id=str(field.pk), scheduled_start=start.isoformat())
        self.assertEqual(response.status_code, 201, response.content)
        second = self.finals.matches.get(leg_of__isnull=True)
        first = self.finals.matches.get(leg_of=second)
        self.assertEqual(first.scheduled_start, start)
        self.assertEqual(second.scheduled_start, start + datetime.timedelta(minutes=self.finals.match_minutes + self.t.default_gap_minutes))
        league = TournamentStage.objects.create(tournament=self.t, name="League", format=TournamentStage.Format.ROUND_ROBIN, sequence=2)
        body = {"home_team_id": str(self.teams[0].pk), "away_team_id": str(self.teams[1].pk), "periods": 2}
        self.assertEqual(self.as_("operate", "post", f"/{self.t.pk}/stages/{league.pk}/matches", body).status_code, 422)
