"""Table stages: seeding a knockout from a stage without groups."""

from api.tests_tournaments import TournamentApiCase
from tournaments.models import Match, TournamentGroup, TournamentStage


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
