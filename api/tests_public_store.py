"""Public web store API (``/public/store``): no login, 404 rules, the two independent open switches, product filtering, checkout, token lookup and pay."""

import datetime
import json
import uuid
from decimal import Decimal

from django.core.cache import cache
from django.db import connection
from django.test import Client, TestCase
from django.utils import timezone

from api.routers import public_store
from controlpanel.tests import login_session
from features.entitlements import Entitlements
from members.models import Member
from shop.models import Discount, InventoryMovement, Order, Product, ProductVariant
from shop.services import catalog, inventory
from shop.settings_models import ShopSettings
from shop.tests import ShopClubMixin

BASE = "/api/v1/public/store"


class PublicStoreTests(ShopClubMixin, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        settings = ShopSettings.current()
        settings.public_shop_open = True
        settings.save()
        self.jersey = self.merch(show_in_public_store=True)

    def call(self, method, path="", payload=None, **extra):
        body = {"data": json.dumps(payload), "content_type": "application/json"} if payload is not None else {}
        response = getattr(Client(), method)(BASE + path, HTTP_HOST=self.host, **body, **extra)
        connection.set_tenant(self.club)
        return response

    def payload(self, product=None, **extra):
        product = product or self.jersey
        line = {"product_id": str(product.pk), "quantity": 2, "unit_price": str(product.price)}
        return {"checkout_id": str(uuid.uuid4()), "name": "Pat Public", "email": "pat@example.test", "lines": [line], **extra}

    def provider(self):
        settings = ShopSettings.current()
        settings.payment_provider = "manual_test"
        settings.save()

    def place(self, **extra):
        return self.call("post", "/orders", self.payload(**extra))

    # --- 404 rules ------------------------------------------------------------------------------------------

    def test_404_on_platform_host_and_without_shop_feature(self):
        response = Client().get(BASE, HTTP_HOST="testserver")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Client().post(BASE + "/orders", data=json.dumps(self.payload()), content_type="application/json", HTTP_HOST="testserver").status_code, 404)
        self.features = Entitlements({})
        for method, path in (("get", ""), ("post", "/orders"), ("get", "/orders/" + "x" * 40), ("post", "/orders/" + "x" * 40 + "/pay")):
            body = self.payload() if path == "/orders" else ({"return_url": ""} if path.endswith("/pay") else None)
            self.assertEqual(self.call(method, path, body).status_code, 404, path)
        self.assertEqual(Order.objects.count(), 0)

    # --- catalogue + switches -------------------------------------------------------------------------------------

    def test_catalog_lists_only_active_public_merchandise_flagged_for_the_store(self):
        self.merch("Hidden", show_in_public_store=False)
        self.merch("Inactive", show_in_public_store=True, is_active=False)
        self.merch("Private", show_in_public_store=True, is_public=False)
        self.merch("Member", show_in_public_store=True, product_type=Product.ProductType.MEMBERSHIP)
        ProductVariant.objects.create(product=self.jersey, name="M", price=Decimal("45.00"))
        body = self.call("get").json()
        self.assertEqual(set(body), {"open", "closed_message", "payment_instructions", "products"})
        self.assertTrue(body["open"])
        self.assertEqual([p["name"] for p in body["products"]], ["Jersey"])
        self.assertEqual(body["products"][0]["variants"][0]["name"], "M")
        self.assertNotIn("viewer_id", body)

    def test_add_all_only_flags_what_the_store_can_show(self):
        hidden = self.merch("Hidden")
        others = [self.merch("Inactive", is_active=False), self.merch("Private", is_public=False), self.merch("Member", product_type=Product.ProductType.MEMBERSHIP)]
        user = self.club.owner
        self.assertEqual(catalog.add_all_to_public_store(user), 1)  # the jersey was already in
        hidden.refresh_from_db()
        self.assertTrue(hidden.show_in_public_store)
        self.assertFalse(Product.objects.filter(pk__in=[p.pk for p in others], show_in_public_store=True).exists())
        self.assertEqual(catalog.add_all_to_public_store(user), 0)

    def test_open_flags_are_independent(self):
        settings = ShopSettings.current()
        settings.shop_open = False  # members' shop closed: the public store stays open
        settings.save()
        self.assertTrue(self.call("get").json()["open"])
        self.assertEqual(self.place().status_code, 201)
        settings.shop_open, settings.public_shop_open, settings.public_closed_message = True, False, "Back in spring"
        settings.save()  # public store closed: members' shop is unaffected
        body = self.call("get").json()
        self.assertEqual((body["open"], body["closed_message"], body["products"]), (False, "Back in spring", []))
        refused = self.place()
        self.assertEqual((refused.status_code, refused.json()["code"], refused.json()["detail"]), (409, "store_closed", "Back in spring"))
        portal = Client().get("/api/v1/portal/shop", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=login_session(self.users["plain"]))
        connection.set_tenant(self.club)
        self.assertTrue(portal.json()["open"])
        self.assertIn("Jersey", [p["name"] for p in portal.json()["products"]])  # the member shop lists it too: it is public merchandise

    # --- checkout ------------------------------------------------------------------------------------------------

    def test_checkout_happy_path_token_lookup_and_notify(self):
        response = self.place()
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(set(body), {"order_id", "number", "total", "token", "payment_url"})
        self.assertEqual((body["total"], body["payment_url"]), ("80.00", None))
        self.assertGreaterEqual(len(body["token"]), 40)
        order = Order.objects.get()
        self.assertEqual((order.public_token, str(order.pk)), (body["token"], body["order_id"]))
        self.assertEqual((order.purchaser.email, order.purchaser.first_name, order.purchaser.last_name), ("pat@example.test", "Pat", "Public"))
        receipt = self.call("get", f"/orders/{body['token']}").json()
        self.assertEqual(set(receipt), {"number", "total", "payment_status", "fulfillment_status", "lines", "payment_url", "created"})
        self.assertEqual((receipt["total"], receipt["payment_status"], receipt["fulfillment_status"]), ("80.00", "pending", "not_ready"))
        self.assertEqual(receipt["lines"], [{"name": "Jersey", "variant": "", "quantity": 2, "amount": "80.00"}])
        self.assertEqual(self.call("get", "/orders/" + "z" * 43).status_code, 404)
        self.assertEqual(self.call("get", "/orders/short").status_code, 404)

    def test_public_orders_stay_out_of_the_members_history(self):
        member = Member.objects.get(email="plain@shop.test")
        self.assertEqual(self.place(email="plain@shop.test").status_code, 201)
        self.assertEqual(Order.objects.get().purchaser, member)
        history = Client().get("/api/v1/portal/shop/orders", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=login_session(self.users["plain"]))
        connection.set_tenant(self.club)
        self.assertEqual(history.json()["results"], [])

    def test_idempotent_replay(self):
        payload = self.payload()
        first = self.call("post", "/orders", payload)
        second = self.call("post", "/orders", payload)
        self.assertEqual((second.status_code, second.json()), (201, first.json()))
        self.assertEqual((Order.objects.count(), Member.objects.filter(email="pat@example.test").count()), (1, 1))

    def test_cart_changed_unknown_product_and_discount(self):
        stale = self.call("post", "/orders", {**self.payload(), "lines": [{**self.payload()["lines"][0], "unit_price": "39.00"}]})
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "cart_changed"))
        window = self.merch("Windowed", show_in_public_store=True, ordering_windows=[{"deadline": str(timezone.localdate()), "estimated_delivery": str(timezone.localdate() + datetime.timedelta(days=9))}])
        moved = self.call("post", "/orders", self.payload(window))
        self.assertEqual((moved.status_code, moved.json()["code"]), (409, "cart_changed"))
        hidden = self.merch("Hidden")
        self.assertEqual(self.call("post", "/orders", self.payload(hidden)).status_code, 422)
        Discount.objects.create(name="Ten", code="TEN", discount_amount=Decimal("10"))
        self.assertEqual(self.place(discount_code="ten").json()["total"], "72.00")  # 10 %
        self.assertEqual(self.place(discount_code="nope").status_code, 422)
        self.assertEqual(Order.objects.count(), 1)

    def test_beneficiaries_are_not_accepted(self):
        payload = self.payload()
        payload["lines"][0]["beneficiary_id"] = str(self.buyer.pk)
        self.assertEqual(self.call("post", "/orders", payload).status_code, 201)
        self.assertIsNone(Order.objects.get().lines.get().beneficiary)

    def test_insufficient_stock(self):
        stocked = self.merch("Stocked", show_in_public_store=True, inventory_managed=True)
        inventory.record_movement(stocked, None, 1, InventoryMovement.Reason.RECEIVED)
        response = self.call("post", "/orders", self.payload(stocked))
        self.assertEqual((response.status_code, response.json()["code"]), (409, "insufficient_stock"))
        self.assertEqual(Order.objects.count(), 0)

    def test_honeypot_pretends_and_saves_nothing(self):
        response = self.place(website="http://spam.test")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["payment_url"], None)
        self.assertEqual((Order.objects.count(), Member.objects.filter(email="pat@example.test").count()), (0, 0))

    def test_rate_limits_per_address_per_email_and_discount_codes(self):
        for _ in range(public_store.PER_EMAIL):
            self.assertEqual(self.place().status_code, 201)
        limited = self.place()
        self.assertEqual((limited.status_code, limited.json()["code"], limited["Retry-After"]), (429, "rate_limited", str(public_store.EMAIL_WINDOW)))
        self.assertEqual(self.place(email="other@example.test").status_code, 201)  # another email, same address: still under the address limit
        cache.clear()
        for _ in range(10):
            self.assertEqual(self.place(email="codes@example.test", discount_code="bad").status_code, 422)
            cache.delete(f"public-store:email:{self.club.schema_name}:codes@example.test")
        blocked = self.place(email="codes@example.test", discount_code="bad")
        self.assertEqual((blocked.status_code, blocked.json()["code"]), (429, "rate_limited"))
        cache.clear()
        for _ in range(public_store.LIMITS["lookup"]):
            self.call("get", "/orders/" + "q" * 43)
        self.assertEqual(self.call("get", "/orders/" + "q" * 43).status_code, 429)

    # --- payment -------------------------------------------------------------------------------------------------

    def test_payment_link_and_return_url_rules(self):
        self.provider()
        ok = self.place(return_url="/store/thanks").json()
        self.assertIn("return=http://", ok["payment_url"])
        self.assertIn("/store/thanks", ok["payment_url"])
        same_host = self.place(return_url=f"https://{self.host}/done", email="b@example.test")
        self.assertEqual(same_host.status_code, 201)
        for bad in ("https://evil.test/x", "//evil.test", "javascript:alert(1)"):
            refused = self.place(return_url=bad, email="c@example.test")
            self.assertEqual((refused.status_code, "return_url" in refused.json()["errors"]), (422, True), bad)
        self.assertEqual(Order.objects.count(), 2)
        free = self.merch("Free", price="0.00", show_in_public_store=True)
        self.assertIsNone(self.call("post", "/orders", self.payload(free)).json()["payment_url"])

    def test_pay_endpoint(self):
        body = self.place().json()
        pay = f"/orders/{body['token']}/pay"
        none = self.call("post", pay, {"return_url": "/x"})
        self.assertEqual((none.status_code, none.json()["code"]), (409, "no_provider"))
        self.provider()
        self.assertEqual(self.call("post", "/orders/" + "z" * 43 + "/pay", {"return_url": "/x"}).status_code, 404)
        self.assertEqual(self.call("post", pay, {"return_url": "https://evil.test"}).status_code, 422)
        link = self.call("post", pay, {"return_url": "/x"})
        self.assertEqual(link.status_code, 200, link.content)
        self.assertTrue(link.json()["payment_url"].startswith("https://pay.example.test/"))
        self.assertEqual(self.call("get", f"/orders/{body['token']}").json()["payment_url"], link.json()["payment_url"])
        order = Order.objects.get()
        from shop.services import payments

        payments.mark_paid(order, method="cash", reference="", actor=None)
        paid = self.call("post", pay, {"return_url": "/x"})
        self.assertEqual((paid.status_code, paid.json()["code"]), (409, "already_paid"))
        self.assertIsNone(self.call("get", f"/orders/{body['token']}").json()["payment_url"])

    # --- management flags ---------------------------------------------------------------------------------------

    def staff(self, method, path, payload, who):
        response = getattr(Client(), method)(
            "/api/v1" + path, data=json.dumps(payload), content_type="application/json", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=login_session(self.users[who])
        )
        connection.set_tenant(self.club)
        return response

    def test_settings_round_trip(self):
        got = self.staff("put", "/shop/settings", {"public_shop_open": False, "public_closed_message": " Closed for now "}, "orders")
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual((got.json()["public_shop_open"], got.json()["public_closed_message"], got.json()["shop_open"]), (False, "Closed for now", True))
        again = self.staff("put", "/shop/settings", {"shop_open": False}, "orders").json()
        self.assertEqual((again["public_shop_open"], again["public_closed_message"], again["shop_open"]), (False, "Closed for now", False))

    def test_product_flag_round_trip_and_merchandise_only(self):
        created = self.staff("post", "/shop/products", {"name": "Cap", "price": "10.00", "show_in_public_store": True}, "products")
        self.assertEqual(created.status_code, 201, created.content)
        self.assertTrue(created.json()["show_in_public_store"])
        product_id = created.json()["id"]
        patched = self.staff("patch", f"/shop/products/{product_id}", {"show_in_public_store": False}, "products")
        self.assertFalse(patched.json()["show_in_public_store"])
        refused = self.staff("post", "/shop/products", {"name": "Fee", "price": "10.00", "product_type": "membership", "show_in_public_store": True}, "products")
        self.assertEqual(refused.status_code, 422)
        self.assertIn("show_in_public_store", refused.json()["errors"])
        self.staff("patch", f"/shop/products/{product_id}", {"show_in_public_store": True}, "products")
        switched = self.staff("patch", f"/shop/products/{product_id}", {"product_type": "membership"}, "products")
        self.assertEqual((switched.status_code, switched.json()["show_in_public_store"]), (200, False))
