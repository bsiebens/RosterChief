"""Switching photo consent on for a whole club through the platform API."""

import datetime

from django.utils import timezone
from django_tenants.utils import schema_context

from club.services import create_club
from controlpanel.models import PlatformAuditLog
from controlpanel.tests import META, PUBLIC, UserApiBase
from events.models import Season
from members.models import AuditEntry, ClubMembership, Member
from members.services import audit as member_audit
from registration.models import RegistrationBatch, RegistrationDetails


class PhotoConsentTests(UserApiBase):
    def setUp(self):
        super().setUp()
        self.club = create_club("Consent FC", self.admin)
        self.path = f"/clubs/{self.club.pk}/photo-consent"
        with schema_context(self.club.schema_name):
            self.ann = Member.objects.create(first_name="Ann", last_name="A")
            Member.objects.create(first_name="Bo", last_name="B", photo_public_consent=True)
            self.total = Member.objects.count()

    def enable(self):
        return self.client.post(self.path, tenant=PUBLIC, META=dict(META), headers={"X-Session-Token": "x"})

    def test_counts_then_enables_everyone_once(self):
        before = self.get(self.path).json()
        self.assertEqual(before["members"], self.total)
        pending = self.total - before["consented"]
        self.assertEqual((before["to_enable"], before["skipped_count"]), (pending, 0))
        r = self.enable()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {"members": self.total, "consented": self.total, "to_enable": 0, "skipped_count": 0, "skipped": [], "updated": pending})
        with schema_context(self.club.schema_name):
            self.ann.refresh_from_db()
            self.assertTrue(self.ann.photo_public_consent)
            self.assertEqual(AuditEntry.objects.filter(member=self.ann, action="member.updated").count(), 1)
            later = Member.objects.create(first_name="Cy", last_name="C")
            self.assertFalse(later.photo_public_consent)  # a one-off, not a setting
        self.assertEqual(PlatformAuditLog.objects.get(action="club.photo_consent_enabled").data, {"updated": pending, "skipped": 0})

    def test_people_who_said_no_are_left_alone(self):
        with schema_context(self.club.schema_name):
            withdrew = Member.objects.create(first_name="Wim", last_name="W")
            member_audit.record(None, "member.updated", member=withdrew, target=withdrew, changes={"photo_public_consent": {"from": True, "to": False}})
            registered = Member.objects.create(first_name="Rik", last_name="R")
            today = timezone.localdate()
            season = Season.objects.create(start_date=today, end_date=today + datetime.timedelta(days=300))
            membership = ClubMembership.objects.create(member=registered, season=season)
            batch = RegistrationBatch.objects.create(contact=self.ann, season=season)
            RegistrationDetails.objects.create(batch=batch, membership=membership, member=registered, entry_kind="player")
        before = self.get(self.path).json()
        self.assertEqual({(row["id"], row["reason"]) for row in before["skipped"]}, {(str(withdrew.pk), "withdrew"), (str(registered.pk), "registered_without")})
        self.assertEqual(before["skipped_count"], 2)
        body = self.enable().json()
        self.assertEqual(body["updated"], before["to_enable"])
        with schema_context(self.club.schema_name):
            self.assertEqual(set(Member.objects.filter(photo_public_consent=False)), {withdrew, registered})
            self.assertTrue(Member.objects.get(pk=self.ann.pk).photo_public_consent)  # only a contact on that registration: never asked
