"""The data migration that turns member records made only for billing into outside payers on their orders, and deletes them. It runs on the model
state as it was then, when ``TournamentTeam`` and ``SponsorAgreement`` still had a ``payer``: those two columns are put back for the test (the
schema change is rolled back with the test's transaction)."""

import datetime
import importlib
from types import SimpleNamespace

from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.utils import timezone

from api.tests_tournaments import TournamentApiCase
from events.models import Event
from members.models import Family, FamilyMembership, Group, GroupMembership, Member
from shop.models import Order, OrderLine, Product
from sponsoring.models import Sponsor, SponsorAgreement
from tournaments.models import TournamentTeam

migration = importlib.import_module("tournaments.migrations.0022_convert_billing_only_members")


class ConvertBillingOnlyMembersTests(TournamentApiCase):
    def setUp(self):
        super().setUp()
        self.apps = MigrationLoader(connection).project_state(("tournaments", "0022_convert_billing_only_members")).apps
        with connection.cursor() as cursor:  # no deferred checks may be pending when a table is altered
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        with connection.schema_editor() as editor:
            for label in ("tournaments.TournamentTeam", "sponsoring.SponsorAgreement"):
                model = self.apps.get_model(label)
                editor.add_field(model, model._meta.get_field("payer"))

    def person(self, key, **extra):
        return Member.objects.create(first_name=key.title(), last_name="Outsider", email=f"{key}@outside.test", **extra)

    def charge(self, member, **extra):
        return Order.objects.create(kind=Order.Kind.CHARGE, purchaser=member, total=0, **extra)

    def run_migration(self):
        migration.convert_billing_only_members(self.apps, SimpleNamespace(connection=connection))

    def assert_converted(self, member, *orders):
        self.assertFalse(Member.objects.filter(pk=member.pk).exists(), member)
        for order in orders:
            order.refresh_from_db()
            self.assertEqual((order.purchaser_id, order.payer_name, order.payer_email), (None, member.get_full_name(), member.email))

    def assert_kept(self, member, *orders):
        self.assertTrue(Member.objects.filter(pk=member.pk).exists(), member)
        for order in orders:
            order.refresh_from_db()
            self.assertEqual((order.purchaser_id, order.payer_name), (member.pk, ""))

    def test_records_made_only_for_billing_are_converted(self):
        charged = self.person("charged")
        charges = [self.charge(charged), self.charge(charged)]
        guest = self.person("guest")
        web = Order.objects.create(purchaser=guest, total=0, public_token="token-guest")
        nameless_email = Member.objects.create(first_name="Cash", last_name="")
        cash = self.charge(nameless_email)
        contact = self.person("contact")
        team = self.foreign(self.make(), "Visitors")
        self.apps.get_model("tournaments.TournamentTeam").objects.filter(pk=team.pk).update(payer_id=contact.pk)
        backer = self.person("backer")
        agreement = SponsorAgreement.objects.create(sponsor=Sponsor.objects.create(name="Acme"), contact_name="B", contact_email=backer.email)
        self.apps.get_model("sponsoring.SponsorAgreement").objects.filter(pk=agreement.pk).update(payer_id=backer.pk)

        self.run_migration()

        self.assert_converted(charged, *charges)
        self.assert_converted(guest, web)
        self.assert_converted(nameless_email, cash)
        self.assert_converted(contact)
        self.assert_converted(backer)
        self.assertTrue(TournamentTeam.objects.filter(pk=team.pk).exists())
        self.assertTrue(SponsorAgreement.objects.filter(pk=agreement.pk).exists())

    def test_anyone_who_is_more_than_a_payer_is_kept(self):
        kept = {}
        kept["login"] = self.users["plain_member"]
        kept["birthday"] = self.person("birthday", date_of_birth=datetime.date(1990, 1, 1))
        kept["phone"] = self.person("phone", phone="+32470123456")
        kept["emergency"] = self.person("emergency", emergency_phone="+32470123456")
        kept["language"] = self.person("language", language="nl")
        kept["license"] = self.person("license", license_number="123")
        kept["photo"] = self.person("photo", profile_photo="members/x/y.jpg")
        kept["staff"] = self.person("staff", club_staff=True)
        kept["family"] = self.person("family")
        FamilyMembership.objects.create(family=Family.objects.create(), member=kept["family"])
        kept["group"] = self.person("group")
        GroupMembership.objects.create(group=Group.objects.create(name="Committee"), member=kept["group"])
        kept["invited"] = self.person("invited")  # the reverse side of a many-to-many field
        # through the join table directly, so that no attendance row (a second reference) is made
        event = Event.objects.create(title="Barbecue", start=timezone.now())
        Event.invited_members.through.objects.create(event=event, member=kept["invited"])
        kept["shopper"] = self.person("shopper")  # an ordinary shop order is not billing for an outsider
        orders = {key: self.charge(member) for key, member in kept.items()}
        Order.objects.create(purchaser=kept["shopper"], total=0)
        kept["beneficiary"] = self.person("beneficiary")  # something was bought for them
        orders["beneficiary"] = self.charge(kept["beneficiary"])
        OrderLine.objects.create(order=orders["beneficiary"], product=Product.objects.create(name="Jersey", price=0), beneficiary=kept["beneficiary"], quantity=1, unit_price=0, line_total=0)
        unbilled = self.person("unbilled")  # a plain contact that billing never referred to

        self.run_migration()

        for key, member in kept.items():
            self.assert_kept(member, orders[key])
        self.assert_kept(unbilled)
