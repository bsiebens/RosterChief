"""Referee planning of a tournament (``/tournaments/{id}/referees``): the pool, the planning rules, hand-made choices and the printouts."""

import datetime
from collections import Counter

from django.utils import timezone

from api.tests_tournaments import TournamentApiCase
from tournaments.models import Match, MatchAttribute, MatchAttributeValue, MatchReferee, ScheduleBlock, Tournament, TournamentField, TournamentReferee, TournamentRosterEntry, TournamentStage
from tournaments.services import printouts
from tournaments.services import referees as svc

DAY = datetime.date(2026, 9, 19)


class RefereePlanningTests(TournamentApiCase):
    def setUp(self):
        super().setUp()
        self.t = self.make(referees_per_match=2, referee_max_consecutive=2, referee_break_minutes=30, default_match_duration_minutes=30)
        self.stage = TournamentStage.objects.create(tournament=self.t, name="Group", format=TournamentStage.Format.ROUND_ROBIN)
        self.rink = TournamentField.objects.create(tournament=self.t, name="Rink 1")
        self.teams = [self.foreign(self.t, name) for name in ("Ants", "Bees", "Crows", "Dogs")]

    # -- helpers --

    def at(self, hhmm):
        return datetime.datetime.combine(DAY, datetime.time.fromisoformat(hhmm), tzinfo=timezone.get_current_timezone())

    def game(self, hhmm, home=0, away=1, field=None, **kw):
        return Match.objects.create(stage=self.stage, field=field or self.rink, scheduled_start=self.at(hhmm) if hhmm else None, home_team=self.teams[home], away_team=self.teams[away], **kw)

    def pool(self, *names, **kw):
        return [TournamentReferee.objects.create(tournament=self.t, external_name=name, **kw) for name in names]

    def names(self, match):
        return sorted(a.display_name for a in match.referees.all())

    def planned(self, referee):
        return sorted(timezone.localtime(a.match.scheduled_start).strftime("%H:%M") for a in referee.assignments.all())

    # -- planning --

    def test_every_game_gets_its_referees_spread_evenly(self):
        games = [self.game(f"{h:02d}:00") for h in range(9, 15)]
        refs = self.pool("A", "B", "C", "D")
        self.assertEqual(svc.generate(self.t), {"assigned_count": 12, "open_places": 0})
        self.assertTrue(all(len(self.names(g)) == 2 for g in games))
        self.assertEqual({r.assignments.count() for r in refs}, {3})

    def test_referees_get_different_colleagues(self):
        games = [self.game(f"{h:02d}:00") for h in range(8, 20)]
        refs = self.pool("A", "B", "C", "D")
        self.assertEqual(svc.generate(self.t)["open_places"], 0)
        pairs = Counter(tuple(self.names(g)) for g in games)
        # 12 games and 6 possible pairs: each pair twice
        self.assertEqual(sorted(pairs.values()), [2] * 6, pairs)
        self.assertEqual({r.assignments.count() for r in refs}, {6})

    def test_a_referee_gets_a_break_after_the_most_games_in_a_row(self):
        for hhmm in ("09:00", "09:30", "10:00", "10:30", "11:00"):
            self.game(hhmm)
        self.t.referees_per_match = 1
        self.t.save()
        (ref,) = self.pool("Solo")
        self.assertEqual(svc.generate(self.t)["open_places"], 1)
        # two in a row, then one slot (30 minutes) free
        self.assertEqual(self.planned(ref), ["09:00", "09:30", "10:30", "11:00"])

    def test_no_referee_on_two_games_at_once_or_without_turnaround(self):
        other = TournamentField.objects.create(tournament=self.t, name="Rink 2")
        self.t.referees_per_match = 1
        self.t.referee_turnaround_minutes = 10
        self.t.save()
        self.game("09:00")
        self.game("09:00", 2, 3, field=other)
        self.game("09:35", field=other)
        (ref,) = self.pool("Solo")
        self.assertEqual(svc.generate(self.t)["open_places"], 2)
        self.assertEqual(ref.assignments.count(), 1)

    def test_time_off_daily_limit_and_own_games_are_respected(self):
        self.t.referees_per_match = 3
        self.t.save()
        morning = self.game("09:00")
        noon = self.game("12:00", 2, 3)
        (away,) = self.pool("Away", unavailable=[{"date": DAY.isoformat(), "start": "08:00", "end": "09:15"}])
        (limited,) = self.pool("Limited", max_games_per_day=1)
        member = self.users["plain_member"]
        TournamentRosterEntry.objects.create(tournament_team=self.teams[2], member=member)  # plays at noon
        player = TournamentReferee.objects.create(tournament=self.t, member=member)
        svc.generate(self.t)
        self.assertEqual(self.planned(away), ["12:00"])
        self.assertEqual(limited.assignments.count(), 1)
        self.assertFalse(noon.referees.filter(referee=player).exists())
        self.assertTrue(morning.referees.filter(referee=player).exists())

    def test_hand_made_choices_survive_planning_again_and_started_games_are_left_alone(self):
        first, second = self.game("09:00"), self.game("11:00")
        done = self.game("13:00", status=Match.Status.COMPLETE)
        a, _b, c = self.pool("A", "B", "C")
        MatchReferee.objects.create(match=done, referee=a, external_name="A", auto_assigned=True)
        svc.set_match_referees(first, [c])
        svc.generate(self.t)
        svc.generate(self.t)
        self.assertEqual(len(self.names(first)), 2)
        self.assertTrue(first.referees.filter(referee=c, auto_assigned=False).exists())
        self.assertEqual(len(self.names(second)), 2)
        self.assertEqual(self.names(done), ["A"])
        self.assertEqual(svc.clear(self.t), 4)
        self.assertEqual(self.names(done), ["A"])

    def test_an_assignment_made_outside_the_pool_is_not_doubled(self):
        match = self.game("09:00")
        member = self.users["plain_member"]
        TournamentReferee.objects.create(tournament=self.t, member=member)
        MatchReferee.objects.create(match=match, member=member)  # as the admin makes it: no pool entry
        self.assertEqual(svc.generate(self.t), {"assigned_count": 0, "open_places": 1})
        self.assertEqual(match.referees.count(), 1)

    # -- API --

    def test_pool_settings_planning_and_manual_changes(self):
        base = f"/{self.t.pk}/referees"
        match = self.game("09:00")
        clash = self.game("09:10", 2, 3, field=TournamentField.objects.create(tournament=self.t, name="Rink 2"))
        self.game(None)
        self.assertEqual(self.as_("operate", "post", f"{base}/generate").status_code, 409)  # nobody in the pool
        member = self.users["plain_member"]
        r = self.as_("operate", "post", base, {"member_id": str(member.pk)})
        self.assertEqual(r.status_code, 201, r.content)
        mid = r.json()["id"]
        self.assertEqual(self.as_("operate", "post", base, {"member_id": str(member.pk)}).status_code, 422)
        self.assertEqual(self.as_("operate", "post", base, {}).status_code, 422)
        self.assertEqual(self.as_("operate", "post", base, {"member_id": str(member.pk), "external_name": "X"}).status_code, 422)
        bad = {"external_name": "Guest", "unavailable": [{"date": "2026-09-19", "start": "12:00", "end": "11:00"}]}
        self.assertEqual(self.as_("operate", "post", base, bad).status_code, 422)
        guest = self.as_("operate", "post", base, {"external_name": "Guest"}).json()["id"]
        r = self.as_("operate", "put", f"{base}/settings", {"per_match": 1, "max_consecutive": 3, "break_minutes": 20, "turnaround_minutes": 5})
        self.assertEqual(r.json()["settings"]["per_match"], 1, r.content)
        r = self.as_("operate", "post", f"{base}/generate")
        self.assertEqual(r.json(), {"assigned_count": 2, "open_places": 0}, r.content)
        # by hand: the same referee on both overlapping games is allowed, and flagged
        for game in (match, clash):
            r = self.as_("operate", "put", f"/{self.t.pk}/matches/{game.pk}/referees", {"referee_ids": [guest]})
            self.assertEqual(r.status_code, 200, r.content)
        doc = r.json()
        self.assertEqual([g["referees"][0]["problems"] for g in doc["games"]], [["overlap"], ["overlap"]])
        self.assertEqual((doc["warning_count"], doc["unscheduled_count"]), (2, 1))
        self.assertEqual(doc["games"][0]["blocked"], {})  # the member is free
        r = self.as_("operate", "patch", f"{base}/{guest}", {"external_name": "Renamed", "max_games_per_day": 4})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.names(match), ["Renamed"])
        self.assertEqual(self.as_("operate", "patch", f"{base}/{mid}", {"external_name": "Nope"}).status_code, 422)
        self.assertEqual(self.as_("operate", "delete", f"{base}/{guest}").status_code, 204)
        self.assertEqual(self.names(match), [])
        self.assertEqual(self.as_("operate", "post", f"{base}/clear").status_code, 200)

    def test_planning_says_so_when_every_game_has_started(self):
        self.game("09:00", status=Match.Status.COMPLETE)
        self.pool("A")
        r = self.as_("operate", "post", f"/{self.t.pk}/referees/generate")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "no_open_games"), r.content)

    def test_a_game_can_need_its_own_number_of_referees(self):
        normal, final = self.game("09:00"), self.game("11:00")
        none = self.game("13:00")
        self.pool("A", "B", "C", "D")
        url = f"/{self.t.pk}/matches/{final.pk}/referees/required"
        self.assertEqual(self.as_("operate", "put", url, {"required": 11}).status_code, 422)
        r = self.as_("operate", "put", url, {"required": 3})
        self.assertEqual([(g["required"], g["required_override"], g["missing"]) for g in r.json()["games"]], [(2, None, 2), (3, 3, 3), (2, None, 2)], r.content)
        self.as_("operate", "put", f"/{self.t.pk}/matches/{none.pk}/referees/required", {"required": 0})
        self.assertEqual(self.as_("operate", "post", f"/{self.t.pk}/referees/generate").json(), {"assigned_count": 5, "open_places": 0})
        self.assertEqual([len(self.names(g)) for g in (normal, final, none)], [2, 3, 0])
        r = self.as_("operate", "put", url, {"required": None})
        self.assertEqual((r.json()["games"][1]["required"], len(self.names(final))), (2, 3), r.content)

    def test_poster_has_a_qr_code_and_the_clubs_colours(self):
        self.assertTrue(printouts.qr_uri("https://club.test/tournaments/2026/cup").startswith("data:image/svg+xml;base64,"))
        self.assertEqual((printouts._text_on("#ffffff"), printouts._text_on("#14213d")), ("#111111", "#ffffff"))
        self.assertEqual({f["family"] for f in printouts._fonts()}, {"Poster Condensed", "Poster Text"})
        self.game("09:00")
        cell = printouts.poster_context(self.t)["days"][0]["lines"][0]["cells"][0][0]
        self.assertEqual((cell["home"], cell["home_colour"]), ("Ants", self.teams[0].foreign_primary_color))

    def test_bench_sheet_has_room_for_statistics_and_penalty_shots(self):
        shots = MatchAttribute.objects.create(tournament=self.t, name="Shots", key="shots")
        knockout = TournamentStage.objects.create(tournament=self.t, name="Final", format=TournamentStage.Format.SINGLE_ELIM, sequence=1)
        played = self.game("09:00")
        MatchAttributeValue.objects.create(match=played, attribute=shots, home_value=7, away_value=0)
        final = Match.objects.create(stage=knockout, field=self.rink, scheduled_start=self.at("10:00"), home_team=self.teams[0], away_team=self.teams[1])
        group, last = printouts.bench_context(self.t)["days"][0]["rows"]
        self.assertEqual((group["overtime"], group["shootout"], group["stats"]), (False, False, [{"name": "Shots", "home": 7, "away": 0}]))
        self.assertEqual((last["overtime"], last["shootout"], last["stats"]), (True, True, [{"name": "Shots", "home": "", "away": ""}]))
        self.assertEqual(self.as_("operate", "get", f"/{final.stage.tournament_id}/schedule/pdf/bench").status_code, 200)

    def test_referee_fees_and_payment_forms(self):
        base = f"/{self.t.pk}/referees"
        self.game("09:00")
        self.game("11:00")
        standard, own = self.pool("Standard", "Own")
        self.assertEqual(self.as_("operate", "put", f"{base}/fee", {"fee": "-1"}).status_code, 422)
        self.assertEqual(self.as_("operate", "put", f"{base}/fee", {"fee": "20"}).status_code, 200)
        self.assertEqual(self.as_("operate", "patch", f"{base}/{own.pk}", {"fee": "27.50"}).status_code, 200)
        svc.generate(Tournament.objects.get(pk=self.t.pk))
        doc = self.as_("operate", "get", base).json()
        self.assertEqual((doc["fee"], doc["total_amount"]), ("20.00", "47.50"), doc)
        self.assertEqual([(r["name"], r["fee"], r["amount"]) for r in doc["referees"]], [("Own", "27.50", "27.50"), ("Standard", None, "20.00")])
        for query in ("", f"?referee_id={standard.pk}&lang=nl"):
            response = self.as_("operate", "get", f"{base}/pdf/payment{query}")
            self.assertEqual(response.status_code, 200, response.content[:300])
            self.assertTrue(response.content.startswith(b"%PDF"))
        self.assertEqual(self.as_("operate", "get", f"{base}/pdf/payment?lang=de").status_code, 422)

    def test_referee_permissions_and_foreign_ids(self):
        other = self.make(name="Other Cup")
        outsider = TournamentReferee.objects.create(tournament=other, external_name="Outsider")
        match = self.game("09:00")
        self.assertEqual(self.as_("plain", "get", f"/{self.t.pk}/referees").status_code, 403)
        self.assertEqual(self.as_("plain", "post", f"/{self.t.pk}/referees", {"external_name": "X"}).status_code, 403)
        self.assertEqual(self.call("get", f"/{self.t.pk}/referees/pdf").status_code, 401)
        self.assertEqual(self.call("get", f"/{self.t.pk}/schedule/pdf/poster").status_code, 401)
        self.assertEqual(self.as_("operate", "put", f"/{self.t.pk}/matches/{match.pk}/referees", {"referee_ids": [str(outsider.pk)]}).status_code, 422)
        self.assertEqual(self.as_("operate", "put", f"/{other.pk}/matches/{match.pk}/referees", {"referee_ids": []}).status_code, 404)
        self.assertEqual(self.as_("operate", "delete", f"/{self.t.pk}/referees/{outsider.pk}").status_code, 404)

    # -- printouts --

    def test_printouts_render(self):
        self.game("09:00")
        self.game("09:30", 2, 3)
        refs = self.pool("A", "B", unavailable=[{"date": DAY.isoformat(), "start": "12:00", "end": "13:00"}])
        svc.generate(self.t)
        ScheduleBlock.objects.create(tournament=self.t, title="Lunch", starts_at=self.at("12:00"), ends_at=self.at("13:00"))
        sheet = printouts.personal_context(self.t, refs[0])["sheets"]
        self.assertEqual([(s["name"], s["game_count"]) for s in sheet], [("A", 2)])
        self.assertEqual(sheet[0]["days"][0]["rows"][0]["colleagues"], ["B"])
        self.assertEqual(printouts.poster_context(self.t)["days"][0]["columns"], ["Rink 1"])
        self.assertEqual(len(printouts.bench_context(self.t, self.rink)["days"][0]["rows"]), 3)
        paths = ["referees/pdf", "referees/pdf/personal", f"referees/pdf/personal?referee_id={refs[0].pk}", "schedule/pdf/bench", f"schedule/pdf/bench?field_id={self.rink.pk}", "schedule/pdf/poster", "schedule/pdf/poster?size=a3"]
        for path in paths:
            response = self.as_("operate", "get", f"/{self.t.pk}/{path}")
            self.assertEqual(response.status_code, 200, (path, response.content[:300]))
            self.assertTrue(response.content.startswith(b"%PDF"), path)
        self.assertEqual(self.as_("operate", "get", f"/{self.t.pk}/schedule/pdf/poster?size=a0").status_code, 422)

