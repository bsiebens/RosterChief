"""Scorekeeper links: who may make them, what the person holding one can and cannot do, and when it stops working."""

import datetime
import json

from django.test import Client
from django.utils import timezone

from api.tests_tournaments import BASE, TournamentApiCase
from tournaments.models import Match, MatchAttribute, TournamentField, TournamentScorekeeper, TournamentStage


class ScorekeeperTests(TournamentApiCase):
    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        self.t = self.make(start_date=today, end_date=today)
        self.stage = TournamentStage.objects.create(tournament=self.t, name="League", format=TournamentStage.Format.ROUND_ROBIN, sequence=1)
        self.field = TournamentField.objects.create(tournament=self.t, name="Rink 1")
        self.other_field = TournamentField.objects.create(tournament=self.t, name="Rink 2")
        home, away = self.foreign(self.t, "Ants"), self.foreign(self.t, "Bees")
        self.game = Match.objects.create(stage=self.stage, field=self.field, home_team=home, away_team=away)
        self.elsewhere = Match.objects.create(stage=self.stage, field=self.other_field, home_team=home, away_team=away)
        response = self.as_("operate", "post", f"/{self.t.pk}/scorekeepers/{self.field.pk}")
        self.assertEqual(response.status_code, 201, response.content)
        self.link = response.json()
        self.access = None

    def public(self, method, path, data=None, access=None, token=None):
        headers = {"HTTP_HOST": self.host}
        if access or self.access:
            headers["HTTP_X_SCOREKEEPER_ACCESS"] = access or self.access
        body = {"data": json.dumps(data), "content_type": "application/json"} if data is not None else {}
        response = getattr(Client(), method)(f"{BASE}/public/tournaments/{self.t.slug}/score/{token or self.link['token']}{path}", **body, **headers)
        self.use_club()
        return response

    def use_club(self):
        from django.db import connection

        connection.set_tenant(self.club)

    def sign_in(self, name="Sam"):
        response = self.public("post", "/access", {"pin": self.link["pin"], "name": name})
        self.assertEqual(response.status_code, 200, response.content)
        self.access = response.json()["access"]

    def test_only_operators_manage_links(self):
        self.assertEqual(self.as_("plain", "get", f"/{self.t.pk}/scorekeepers").status_code, 403)
        self.assertEqual(self.as_("plain", "post", f"/{self.t.pk}/scorekeepers/{self.field.pk}").status_code, 403)
        rows = self.as_("operate", "get", f"/{self.t.pk}/scorekeepers").json()["results"]
        self.assertEqual([r["link"] is not None for r in rows], [True, False])

    def test_pin_is_required_and_guessing_is_limited(self):
        self.assertEqual(self.public("get", "/matches").status_code, 401)
        self.assertEqual(self.public("get", "/matches", access="forged").status_code, 401)
        wrong = "000000" if self.link["pin"] != "000000" else "111111"
        for _ in range(10):
            self.assertEqual(self.public("post", "/access", {"pin": wrong, "name": "Sam"}).status_code, 401)
        self.assertEqual(self.public("post", "/access", {"pin": self.link["pin"], "name": "Sam"}).status_code, 429)

    def test_scores_a_game_and_records_the_name(self):
        self.sign_in("Sam Parent")
        self.assertEqual([m["id"] for m in self.public("get", "/matches").json()["results"]], [str(self.game.pk)])
        self.assertEqual(self.public("post", f"/matches/{self.game.pk}/start", {}).status_code, 200)
        goal = self.public("post", f"/matches/{self.game.pk}/events", {"type": "goal", "side": "home", "player": "#7"})
        self.assertEqual(goal.status_code, 201, goal.content)
        self.assertEqual(self.public("patch", f"/matches/events/{goal.json()['id']}", {"note": "rebound"}).status_code, 200)
        done = self.public("post", f"/matches/{self.game.pk}/result", {"score_home": 1, "score_away": 0})
        self.assertEqual(done.status_code, 200, done.content)
        self.game.refresh_from_db()
        self.assertEqual((self.game.status, self.game.result_entered_by), (Match.Status.COMPLETE, "Sam Parent"))
        # closed to the scorekeeper from here on
        self.assertEqual(self.public("post", f"/matches/{self.game.pk}/result", {"score_home": 9, "score_away": 0}).status_code, 409)
        self.assertEqual(self.public("delete", f"/matches/events/{goal.json()['id']}").status_code, 409)
        # a correction by staff clears the name
        self.assertEqual(self.as_("operate", "post", f"/matches/{self.game.pk}/result", {"score_home": 2, "score_away": 0}).status_code, 200)
        self.game.refresh_from_db()
        self.assertEqual(self.game.result_entered_by, "")

    def test_manual_stats_are_entered_with_the_final_score(self):
        MatchAttribute.objects.create(tournament=self.t, name="Shots", key="shots", source=MatchAttribute.Source.MANUAL, position=0)
        self.sign_in()
        self.assertEqual(self.public("get", f"/matches/{self.game.pk}/events").json()["manual_attributes"], [{"key": "shots", "name": "Shots"}])
        self.public("post", f"/matches/{self.game.pk}/start", {})
        done = self.public("post", f"/matches/{self.game.pk}/result", {"score_home": 1, "score_away": 0, "attributes": {"shots": {"home": 12, "away": 9}}})
        self.assertEqual(done.status_code, 200, done.content)
        self.assertEqual(done.json()["match"]["attributes"]["shots"], {"home": 12, "away": 9})

    def test_other_fields_are_out_of_reach(self):
        self.sign_in()
        for method, path, data in (("get", "/events", None), ("post", "/start", {}), ("post", "/result", {"score_home": 1, "score_away": 0})):
            self.assertEqual(self.public(method, f"/matches/{self.elsewhere.pk}{path}", data).status_code, 404, path)

    def test_result_needs_a_started_game(self):
        self.sign_in()
        self.assertEqual(self.public("post", f"/matches/{self.game.pk}/result", {"score_home": 1, "score_away": 0}).status_code, 409)

    def test_revoking_and_renewing_end_the_session(self):
        self.sign_in()
        old = self.link["token"]
        self.link = self.as_("operate", "post", f"/{self.t.pk}/scorekeepers/{self.field.pk}").json()
        self.assertEqual(self.public("get", "/matches", token=old).status_code, 404)
        self.assertEqual(self.public("get", "/matches").status_code, 401)
        self.assertEqual(self.as_("operate", "delete", f"/{self.t.pk}/scorekeepers/{self.field.pk}").status_code, 204)
        self.assertFalse(TournamentScorekeeper.objects.exists())

    def test_only_on_the_tournament_days(self):
        self.sign_in()
        yesterday = timezone.localdate() - datetime.timedelta(days=1)
        self.t.start_date = self.t.end_date = yesterday
        self.t.save()
        self.assertEqual(self.public("get", "/matches").status_code, 403)
        self.assertEqual(self.public("post", "/access", {"pin": self.link["pin"], "name": "Sam"}).status_code, 403)
        self.assertFalse(self.public("get", "").json()["open"])

    def test_personal_login_is_not_involved(self):
        self.sign_in()
        game = self.public("get", f"/matches/{self.game.pk}/events").json()
        self.assertNotIn("contact_email", json.dumps(game))
        self.assertEqual(Client().get(f"{BASE}/tournaments/{self.t.pk}/scores", HTTP_HOST=self.host, HTTP_X_SCOREKEEPER_ACCESS=self.access).status_code, 401)
