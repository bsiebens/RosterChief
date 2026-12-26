"""Buyers who are not members: web store checkout makes no member record, and emails, discounts, vouchers, invoices, delivery and the
production CSV all work from the name and email kept on the order."""

import datetime
import json
import uuid
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.test import Client, TestCase
from django.utils import timezone

from formbuilder.services.management import Conflict
from members.models import Member
from members.services.errors import Invalid
from shop.models import Discount, Order, Voucher
from shop.services import delivery, invoices, notifications, orders, payments, production, vouchers
from shop.services.payers import Payer
from shop.settings_models import ShopSettings
from shop.tests import ShopClubMixin

BASE = "/api/v1/public/store"


class OutsidePayerStoreTests(ShopClubMixin, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        settings = ShopSettings.current()
        settings.public_shop_open = True
        settings.save()
        self.jersey = self.merch(show_in_public_store=True)
        patcher = mock.patch("shop.services.notifications.dispatch")
        patcher.start()
        self.addCleanup(patcher.stop)

    def place(self, email="pat@example.test", name="Pat Public", **extra):
        line = {"product_id": str(self.jersey.pk), "quantity": 1, "unit_price": str(self.jersey.price)}
        body = {"checkout_id": str(uuid.uuid4()), "name": name, "email": email, "lines": [line], **extra}
        response = Client().post(BASE + "/orders", data=json.dumps(body), content_type="application/json", HTTP_HOST=self.host)
        connection.set_tenant(self.club)
        return response

    def outside_order(self, **kwargs):
        return orders.create_order(None, payer=Payer(name="Pat Public", email="pat@example.test"), specs=[orders.LineSpec(self.jersey, None, 1)], **kwargs)

    def test_store_buyer_gets_no_member_record(self):
        before = Member.objects.count()
        self.assertEqual(self.place().status_code, 201)
        order = Order.objects.get()
        self.assertEqual((order.purchaser, order.payer_name, order.payer_email), (None, "Pat Public", "pat@example.test"))
        self.assertEqual(Member.objects.count(), before)

    def test_store_buyer_with_a_members_email_is_linked_to_the_member(self):
        self.assertEqual(self.place(email="BEA@shop.test").status_code, 201)
        order = Order.objects.get()
        self.assertEqual((order.purchaser, order.payer_name, order.payer_email), (self.buyer, "", ""))

    def test_once_per_person_discount_is_matched_on_the_email(self):
        Discount.objects.create(name="Welcome", code="WELCOME", discount_type="fixed_amount", discount_amount=Decimal("5"))
        self.assertEqual(self.place(discount_code="WELCOME").status_code, 201)
        again = self.place(email="PAT@example.test", discount_code="WELCOME")
        self.assertEqual((again.status_code, list(again.json()["errors"])), (422, ["discount_code"]))
        self.assertEqual(self.place(email="sam@example.test", discount_code="WELCOME").status_code, 201)

    def test_email_greets_the_outsider_by_first_name_at_their_address(self):
        notifications.send("placed", self.outside_order())
        self.assertEqual([m.to for m in mail.outbox], [["pat@example.test"]])
        self.assertIn("Hallo Pat,", mail.outbox[0].body)

    def test_invoice_delivery_search_and_csv_name_the_outsider(self):
        order = self.outside_order()
        self.assertEqual(invoices.billing_snapshot(order)["purchaser"], {"name": "Pat Public", "email": "pat@example.test"})
        batch = production.create_batch(self.owner, [order.lines.get().pk])
        self.assertIn("Pat Public", production.batch_csv(batch))
        Order.objects.filter(pk=order.pk).update(fulfillment_status=Order.FulfillmentStatus.READY_FOR_PICKUP)
        self.assertEqual(list(delivery.waiting_queryset("publ")), [order])

    def test_outsiders_only_use_general_vouchers(self):
        order = self.outside_order()
        expiry = timezone.localdate() + datetime.timedelta(days=30)
        general = Voucher.objects.create(amount=Decimal("10"), expiry_date=expiry)
        personal = Voucher.objects.create(amount=Decimal("10"), expiry_date=expiry, issued_to=self.buyer)
        self.assertEqual([row["id"] for row in vouchers.available_for_order(order)], [general.pk])
        with self.assertRaises((Invalid, Conflict)):
            orders.apply_voucher(order, personal)
        orders.apply_voucher(order, general)
        self.assertEqual(payments.amount_paid(order), Decimal("10"))
