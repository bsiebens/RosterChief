"""Clubs that manage their invoices externally can change invoice numbers at any time, and send an invoice only when staff say so
(``club.invoice_numbers``); other clubs cannot."""

import datetime
from unittest import mock

from django.core import mail
from django.test import Client, TestCase
from django.utils import timezone
from django_tenants.utils import schema_context

from api.tests_charges import ChargesBase
from api.tests_registration import RegistrationMixin
from club.models import Club
from members.models import AuditEntry
from registration.models import RegistrationBatch
from shop.models import Invoice, Order
from shop.services import charges, invoices, notifications
from shop.settings_models import ShopNumberSequence


def external(club, on=True):
    Club.objects.filter(pk=club.pk).update(invoices_external=on)
    club.invoices_external = on


class ShopAndChargeNumberTests(ChargesBase):
    def put(self, path, number, who="charges"):
        return self.call("put", path, who=who, data={"number": number})

    def test_numbers_are_fixed_unless_the_club_manages_invoices_externally(self):
        charge = self.sent()
        self.assertFalse(charge["number_editable"])
        r = self.put(f"/finance/charges/{charge['id']}/number", "EXT-1")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "numbering_not_external"))
        self.assertEqual(Invoice.objects.get(order_id=charge["id"]).number, charge["number"])

    def test_a_sent_charge_can_be_renumbered_more_than_once(self):
        external(self.club)
        charge = self.sent()
        self.assertTrue(charge["number_editable"])
        with mock.patch("shop.services.invoices.drop_cached_invoice_pdf") as drop:
            r = self.put(f"/finance/charges/{charge['id']}/number", "  2026/0042  ")
        self.assertEqual((r.status_code, r.json()["number"]), (200, "2026/0042"), r.content)
        self.assertEqual(drop.call_count, 2)  # once for the change: the invoice and the payment slip copy
        self.assertEqual(self.put(f"/finance/charges/{charge['id']}/number", "2026/0043").json()["number"], "2026/0043")
        entry = AuditEntry.objects.filter(action="invoice.number_changed").latest("created")
        self.assertEqual(entry.changes["number"], {"from": "2026/0042", "to": "2026/0043"})

    def test_blank_taken_and_unusable_numbers_are_refused(self):
        external(self.club)
        first, second = self.sent(), self.sent()
        for number in ("", "   ", first["number"], 'a"b', "a\nb", "x" * 256):
            r = self.put(f"/finance/charges/{second['id']}/number", number)
            self.assertEqual(r.status_code, 422, (number, r.content))
            self.assertIn("number", r.json()["errors"])
        self.assertEqual(Invoice.objects.get(order_id=second["id"]).number, second["number"])

    def test_a_draft_has_no_number_to_change(self):
        external(self.club)
        draft = self.draft()
        self.assertFalse(draft["number_editable"])
        self.assertEqual(self.put(f"/finance/charges/{draft['id']}/number", "EXT-1").status_code, 409)

    def test_shop_invoice_with_its_own_permission(self):
        external(self.club)
        invoice = invoices.create_invoice(Order.objects.create(purchaser=self.buyer, total=0))
        path = f"/shop/invoices/{invoice.pk}/number"
        self.assertEqual(self.put(path, "EXT-9", who="charges").status_code, 403)
        r = self.put(path, "EXT-9", who="invoices")
        self.assertEqual((r.status_code, r.json()["number"], r.json()["number_editable"]), (200, "EXT-9", True), r.content)


class HeldChargeAndShopTests(ChargesBase):
    def release(self, path, who="charges", **data):
        return self.call("post", f"{path}/release", who=who, data=data)

    def member_charges(self):
        from api.routers.portal import _charges

        return list(_charges({self.buyer.pk: self.buyer}))

    def test_without_the_flag_nothing_is_held(self):
        charge = self.sent()
        self.assertFalse(charge["held"])
        self.assertEqual(self.release(f"/finance/charges/{charge['id']}").json()["code"], "already_sent")

    def test_a_charge_stays_with_the_club_until_it_is_released(self):
        external(self.club)
        charge = self.sent()
        self.assertEqual((charge["held"], charge["can_remind"]), (True, False))
        self.assertEqual(self.member_charges(), [])
        self.assertEqual(notifications.send("charge", Order.objects.get(pk=charge["id"])), 0)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.call("post", f"/finance/charges/{charge['id']}/remind", data={}).status_code, 409)

        r = self.release(f"/finance/charges/{charge['id']}")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "automatic_number"))
        self.dispatch.reset_mock()
        r = self.release(f"/finance/charges/{charge['id']}", confirm_automatic=True)
        self.assertEqual((r.status_code, r.json()["held"]), (200, False), r.content)
        self.dispatch.assert_called_once_with("charge", Order.objects.get(pk=charge["id"]).pk)
        self.assertEqual(len(self.member_charges()), 1)

    def test_a_replaced_number_needs_no_extra_confirmation(self):
        external(self.club)
        charge = self.sent()
        self.call("put", f"/finance/charges/{charge['id']}/number", data={"number": "EXT-5"})
        self.assertEqual(self.release(f"/finance/charges/{charge['id']}").status_code, 200)

    def test_the_payment_term_starts_at_release_and_nothing_is_overdue_before(self):
        external(self.club)
        charge = self.sent()
        today = timezone.localdate()
        Invoice.objects.filter(order_id=charge["id"]).update(issued_at=timezone.now() - datetime.timedelta(days=40), due_date=today - datetime.timedelta(days=10))
        self.assertNotEqual(self.call("get", f"/finance/charges/{charge['id']}").json()["status"], "overdue")
        self.assertEqual(charges.send_due_reminders(today), {"reminders": 0})
        r = self.release(f"/finance/charges/{charge['id']}", confirm_automatic=True)
        self.assertEqual(r.json()["due_date"], str(today + datetime.timedelta(days=30)))

    def test_a_shop_invoice_is_held_until_released(self):
        external(self.club)
        order = Order.objects.create(purchaser=self.buyer, total=0)
        invoice = invoices.create_invoice(order)
        self.assertTrue(invoice.held)
        from api.routers.portal_shop import _receipt

        self.assertIsNone(_receipt(Order.objects.get(pk=order.pk))["invoice_number"])
        self.dispatch.reset_mock()
        r = self.release(f"/shop/invoices/{invoice.pk}", who="invoices", confirm_automatic=True)
        self.assertEqual((r.status_code, r.json()["held"]), (200, False), r.content)
        self.dispatch.assert_called_once_with("invoice", order.pk)
        notifications.send("invoice", Order.objects.get(pk=order.pk))
        self.assertIn(invoice.number, mail.outbox[-1].subject)


class RegistrationNumberTests(RegistrationMixin, TestCase):
    def confirmed(self):
        batch = self.batch()
        r = self.staff("post", f"/registrations/{batch.pk}/confirm", {"send": False})
        self.assertEqual(r.status_code, 200, r.content)
        return batch, r.json()

    def put(self, batch, number):
        return self.staff("put", f"/registrations/{batch.pk}/invoice-number", {"number": number})

    def test_fixed_by_default(self):
        batch, body = self.confirmed()
        self.assertFalse(body["number_editable"])
        self.assertEqual(self.put(batch, "EXT-1").status_code, 409)

    def test_renumber_when_managed_externally(self):
        external(self.club)
        batch, body = self.confirmed()
        self.assertTrue(body["number_editable"])
        r = self.put(batch, "EXT-1")
        self.assertEqual((r.status_code, r.json()["invoice_number"]), (200, "EXT-1"), r.content)
        self.assertEqual(RegistrationBatch.objects.get(pk=batch.pk).invoice_number, "EXT-1")
        self.assertEqual(self.put(batch, "x" * 51).status_code, 422)

    def test_unconfirmed_has_no_number_to_change(self):
        external(self.club)
        r = self.put(self.batch(), "EXT-1")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "not_confirmed"))

    def test_a_renumbered_invoice_does_not_free_its_number(self):
        external(self.club)
        batch, body = self.confirmed()
        first = body["invoice_number"]
        self.assertEqual(self.put(batch, "EXT-1").status_code, 200)
        self.assertEqual(int(self.confirmed()[1]["invoice_number"][-4:]), int(first[-4:]) + 1)

    def test_numbers_issued_before_the_counter_existed_are_not_reused(self):
        external(self.club)
        batch, body = self.confirmed()
        with schema_context(self.club.schema_name):
            ShopNumberSequence.objects.filter(kind="registration").delete()
        self.assertEqual(self.put(batch, "EXT-1").status_code, 200)
        self.assertNotEqual(self.confirmed()[1]["invoice_number"], body["invoice_number"])

    def test_a_typed_number_is_skipped_and_does_not_move_the_sequence(self):
        external(self.club)
        batch, body = self.confirmed()
        prefix = body["invoice_number"][:-4]
        self.assertEqual(self.put(batch, f"{prefix}0002").status_code, 200)
        self.assertEqual(self.confirmed()[1]["invoice_number"], f"{prefix}0003")
        self.assertEqual(self.put(batch, f"{prefix}9000").status_code, 200)
        self.assertEqual(self.confirmed()[1]["invoice_number"], f"{prefix}0004")

    def test_the_invoice_waits_until_it_is_released(self):
        external(self.club)
        batch = self.batch()
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            body = self.staff("post", f"/registrations/{batch.pk}/confirm", {"send": True}).json()
        number = body["invoice_number"]
        self.assertTrue(body["invoice_held"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn(number, mail.outbox[0].subject + mail.outbox[0].body)
        self.assertFalse(mail.outbox[0].attachments)

        public = Client().get(f"/api/v1/public/registration/status/{batch.status_token}", HTTP_HOST=self.host).json()
        self.assertEqual((public["invoice_number"], public["invoice"], public["people"][0]["fee"]), (None, None, None))
        self.assertEqual(self.staff("post", f"/registrations/{batch.pk}/resend-invoice", {}).status_code, 409)

        r = self.staff("post", f"/registrations/{batch.pk}/release-invoice", {})
        self.assertEqual((r.status_code, r.json()["code"]), (409, "automatic_number"))
        self.assertEqual(self.put(batch, "EXT-7").status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.staff("post", f"/registrations/{batch.pk}/release-invoice", {})
        self.assertEqual((r.status_code, r.json()["invoice_held"]), (200, False), r.content)
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn("EXT-7", mail.outbox[1].subject)
        public = Client().get(f"/api/v1/public/registration/status/{batch.status_token}", HTTP_HOST=self.host).json()
        self.assertEqual(public["invoice_number"], "EXT-7")
