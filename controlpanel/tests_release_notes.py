"""Release notes: written in the control panel, shown once to each club admin or staff member."""

import datetime
import json
from unittest import mock

from django.db import connection
from django.test import Client, TestCase
from django.utils import timezone

from club.models import Club, Domain
from club.services import create_club
from controlpanel.models import PlatformAuditLog, ReleaseNote
from controlpanel.services import release_notes
from controlpanel.tests import META, PUBLIC, UserApiBase, login_session, make_user

BASE = "/api/v1"


class ReleaseNoteApiTests(UserApiBase):
    def put(self, path, body):
        return self.client.put(path, json=body, tenant=PUBLIC, META=dict(META), headers={"X-Session-Token": "x"})

    def make(self, publish=False, **extra):
        r = self.post("/release-notes", {"version": "1.1.0", "title": "New things", "body": "Hello **world**\n\n<script>alert(1)</script>", "publish": publish, **extra})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_draft_then_publish_renders_sanitised_html(self):
        note = self.make()
        self.assertIsNone(note["published_at"])
        self.assertIn("<strong>world</strong>", note["body_html"])
        self.assertNotIn("<script", note["body_html"])
        r = self.post(f"/release-notes/{note['id']}/publish")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNotNone(r.json()["published_at"])
        self.assertEqual(list(PlatformAuditLog.objects.order_by("created").values_list("action", flat=True)), ["release_note.created", "release_note.published"])

    def test_publish_straight_away_and_edit_keeps_publication(self):
        note = self.make(publish=True)
        first = note["published_at"]
        r = self.put(f"/release-notes/{note['id']}", {"version": "1.1.1", "title": "Fixed typo", "body": "ok"})
        self.assertEqual((r.status_code, r.json()["version"], r.json()["published_at"]), (200, "1.1.1", first))

    def test_blank_fields_are_refused(self):
        r = self.post("/release-notes", {"version": "  ", "title": "x", "body": "y"})
        self.error(r, 422, "validation_error")

    def test_preview_unpublish_delete_and_staff_cannot_write(self):
        self.assertIn("<em>a</em>", self.post("/release-notes/preview", {"body": "*a*"}).json()["html"])
        note = self.make(publish=True)
        self.assertIsNone(self.post(f"/release-notes/{note['id']}/unpublish").json()["published_at"])
        self.assertEqual(self.client.delete(f"/release-notes/{note['id']}", tenant=PUBLIC, META=dict(META), headers={"X-Session-Token": "x"}).status_code, 204)
        self.assertFalse(ReleaseNote.objects.exists())
        self.current = make_user("staff@example.com", level="staff")
        self.assertEqual(self.get("/release-notes").status_code, 403)


class UnseenRulesTests(TestCase):
    def setUp(self):
        self.user = make_user("a@x.test")
        self.other = make_user("b@x.test")
        self.now = timezone.now()

    def note(self, days_ago=1, published=True):
        return ReleaseNote.objects.create(version="1", title="t", body="b", published_at=self.now - datetime.timedelta(days=days_ago) if published else None)

    def test_unseen_window_drafts_and_per_user_dismissal(self):
        fresh, old, draft = self.note(1), self.note(release_notes.POPUP_DAYS + 1), self.note(published=False)
        self.assertEqual(list(release_notes.unseen_for(self.user, self.now)), [fresh])
        self.assertEqual(release_notes.dismiss(self.user, [fresh.pk, draft.pk]), 1)
        self.assertEqual(release_notes.dismiss(self.user, [fresh.pk]), 0)
        self.assertEqual(list(release_notes.unseen_for(self.user, self.now)), [])
        self.assertEqual(list(release_notes.unseen_for(self.other, self.now)), [fresh])
        self.assertNotIn(old, release_notes.unseen_for(self.other, self.now))


class ClubPopupApiTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls._mfa = mock.patch("authorization.middleware.is_local_development", return_value=True)
        cls._mfa.start()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        connection.set_schema_to_public()
        cls._mfa.stop()

    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user("owner@notes.test", first="Olivia", last="Owner")
        public = Club(schema_name="public", name="Platform", owner=cls.owner)
        public.auto_create_schema = False
        public.save()
        Domain.objects.create(domain="testserver", tenant=public, is_primary=True)
        cls.club = create_club("Notes FC", cls.owner)
        cls.host = Domain.objects.get(tenant=cls.club, is_primary=True).domain

    def call(self, method, path, user, data=None, host=None):
        headers = {"HTTP_HOST": host or self.host, "HTTP_X_SESSION_TOKEN": login_session(user)}
        body = {"data": json.dumps(data), "content_type": "application/json"} if data is not None else {}
        return getattr(Client(), method)(BASE + path, **body, **headers)

    def test_list_close_and_never_again(self):
        note = ReleaseNote.objects.create(version="1.1.0", title="Hi", body="**bold**", published_at=timezone.now())
        ReleaseNote.objects.create(version="9", title="Draft", body="x")
        r = self.call("get", "/release-notes", self.owner)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([(n["version"], n["title"]) for n in r.json()], [("1.1.0", "Hi")])
        self.assertIn("<strong>bold</strong>", r.json()[0]["body_html"])
        self.assertEqual(self.call("post", "/release-notes/dismiss", self.owner, {"ids": [str(note.pk)]}).status_code, 204)
        self.assertEqual(self.call("get", "/release-notes", self.owner).json(), [])

    def test_club_picker_host_has_none_and_outsiders_are_refused(self):
        ReleaseNote.objects.create(version="1", title="t", body="b", published_at=timezone.now())
        self.assertEqual(self.call("get", "/release-notes", self.owner, host="testserver").json(), [])
        stranger = make_user("stranger@notes.test")
        self.assertEqual(self.call("get", "/release-notes", stranger).status_code, 403)
