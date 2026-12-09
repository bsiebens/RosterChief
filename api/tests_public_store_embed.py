"""The public store on other websites: status endpoint, absolute catalogue URLs, CORS middleware, embed settings, cross-site return URLs, unpaid-order expiry
and the checkout paths (personalization, discounts, closed store, pay) that the main public store tests do not reach."""

import datetime
import io
import json
import tempfile
import uuid
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from api.routers import public_store
from controlpanel.tests import login_session
from formbuilder.services.management import Conflict
from members.services.errors import Invalid
from shop.models import Discount, InventoryMovement, Order, Payment, ProductAttachment, ProductImage
from shop.services import embed, inventory, payments
from shop.settings_models import ShopSettings
from shop.tests import ShopClubMixin

BASE = "/api/v1/public/store"
ALLOWED = "https://www.club.be"
OTHER = "https://evil.test"


class EmbedTests(ShopClubMixin, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        settings = ShopSettings.current()
        settings.public_shop_open = True
        settings.save()
        self.jersey = self.merch(show_in_public_store=True)

    def call(self, method, path="", payload=None, origin=None, host=None, **extra):
        body = {"data": json.dumps(payload), "content_type": "application/json"} if payload is not None else {}
        if origin:
            extra["HTTP_ORIGIN"] = origin
        response = getattr(Client(), method)(BASE + path, HTTP_HOST=host or self.host, **body, **extra)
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

    def allow(self, *origins):
        settings = ShopSettings.current()
        settings.embed_origins = list(origins or [ALLOWED])
        settings.save()

    def place(self, origin=None, **extra):
        return self.call("post", "/orders", self.payload(**extra), origin=origin)

    def staff(self, payload):
        response = Client().put("/api/v1/shop/settings", data=json.dumps(payload), content_type="application/json", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=login_session(self.users["orders"]))
        connection.set_tenant(self.club)
        return response

    def png(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(buf, "PNG")
        return SimpleUploadedFile("p.png", buf.getvalue(), content_type="image/png")

    # --- 1. status ------------------------------------------------------------------------------------------------

    def test_status_shape_and_cache_header(self):
        response = self.call("get", "/status")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "public, max-age=60")
        body = response.json()
        self.assertEqual(
            set(body), {"open", "closed_message", "club_name", "currency", "contact_email", "terms_url", "prices_include_vat", "online_payment", "payment_instructions", "ordering_allowed"}
        )
        self.assertEqual((body["open"], body["club_name"], body["currency"], body["online_payment"], body["ordering_allowed"]), (True, "Shop FC", "EUR", False, None))
        self.provider()
        self.assertTrue(self.call("get", "/status").json()["online_payment"])

    def test_status_closed_message_only_while_closed(self):
        settings = ShopSettings.current()
        settings.public_closed_message = "Back in spring"
        settings.save()
        self.assertEqual(self.call("get", "/status").json()["closed_message"], "")
        settings.public_shop_open = False
        settings.save()
        body = self.call("get", "/status").json()
        self.assertEqual((body["open"], body["closed_message"]), (False, "Back in spring"))

    def test_status_404_on_platform_host(self):
        self.assertEqual(self.call("get", "/status", host="testserver").status_code, 404)

    def test_status_terms_url_and_vat_flag(self):
        settings = ShopSettings.current()
        settings.public_terms_url = "https://club.be/terms"
        settings.vat_mode = ShopSettings.VatMode.INCLUDED
        settings.save()
        body = self.call("get", "/status").json()
        self.assertEqual((body["terms_url"], body["prices_include_vat"]), ("https://club.be/terms", True))

    def test_status_ordering_allowed_by_origin(self):
        self.allow()
        self.assertIsNone(self.call("get", "/status").json()["ordering_allowed"])
        self.assertTrue(self.call("get", "/status", origin=f"https://{self.host}").json()["ordering_allowed"])
        self.assertTrue(self.call("get", "/status", origin=ALLOWED).json()["ordering_allowed"])
        self.assertTrue(self.call("get", "/status", origin="https://WWW.club.be").json()["ordering_allowed"])
        self.assertFalse(self.call("get", "/status", origin=OTHER).json()["ordering_allowed"])

    def test_status_shares_the_catalog_throttle(self):
        for _ in range(public_store.LIMITS["catalog"]):
            self.assertEqual(self.call("get", "/status").status_code, 200)
        self.assertEqual(self.call("get", "/status").status_code, 429)
        self.assertEqual(self.call("get").status_code, 429)  # the catalogue draws on the same counter
        self.assertEqual(self.call("get", f"/products/{self.jersey.slug}").status_code, 429)

    # --- 2. catalogue ---------------------------------------------------------------------------------------------

    def test_catalog_urls_are_absolute_gallery_main_first_and_slug(self):
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            ProductImage.objects.create(product=self.jersey, image=self.png(), ordering=0, alt="back")
            ProductImage.objects.create(product=self.jersey, image=self.png(), ordering=5, is_main=True, alt="front")
            ProductAttachment.objects.create(product=self.jersey, file=SimpleUploadedFile("guide.txt", b"hi"), title="Size guide")
            product = self.call("get").json()["products"][0]
        prefix = f"http://{self.host}/media/"
        self.assertTrue(product["image_url"].startswith(prefix), product["image_url"])
        self.assertTrue(product["files"][0]["url"].startswith(prefix), product["files"])
        self.assertEqual([image["alt"] for image in product["images"]], ["front", "back"])
        self.assertTrue(all(image["url"].startswith(prefix) for image in product["images"]))
        self.assertEqual(product["image_url"], product["images"][0]["url"])
        self.assertEqual(product["slug"], self.jersey.slug)
        self.assertEqual(product["slug"], "jersey")

    def test_catalog_without_images_has_no_image_url(self):
        product = self.call("get").json()["products"][0]
        self.assertEqual((product["images"], product["files"]), ([], []))
        self.assertFalse(product["image_url"])

    def test_vat_rate_only_when_prices_include_vat(self):
        self.jersey.vat_rate = Decimal("21.00")
        self.jersey.save()
        self.assertIsNone(self.call("get").json()["products"][0]["vat_rate"])
        settings = ShopSettings.current()
        settings.vat_mode = ShopSettings.VatMode.INCLUDED
        settings.save()
        self.assertEqual(self.call("get").json()["products"][0]["vat_rate"], "21.00")
        self.assertEqual(self.call("get", "/products/jersey").json()["vat_rate"], "21.00")

    def test_closed_store_lists_no_products(self):
        settings = ShopSettings.current()
        settings.public_shop_open = False
        settings.save()
        self.assertEqual(self.call("get").json()["products"], [])

    def test_product_detail(self):
        response = self.call("get", "/products/jersey")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "public, max-age=60")
        self.assertEqual((response.json()["name"], response.json()["slug"]), ("Jersey", "jersey"))

    def test_product_detail_404s(self):
        hidden = self.merch("Hidden")
        self.assertEqual(self.call("get", f"/products/{hidden.slug}").status_code, 404)
        self.assertEqual(self.call("get", "/products/nope").status_code, 404)
        settings = ShopSettings.current()
        settings.public_shop_open = False
        settings.save()
        self.assertEqual(self.call("get", "/products/jersey").status_code, 404)

    # --- 3. CORS --------------------------------------------------------------------------------------------------

    def test_reads_are_open_to_any_origin(self):
        for path in ("/status", "", "/products/jersey"):
            response = self.call("get", path, origin=OTHER)
            self.assertEqual(response.status_code, 200, path)
            self.assertEqual(response["Access-Control-Allow-Origin"], "*", path)
            self.assertIn("Origin", response["Vary"], path)

    def test_reads_get_no_header_without_origin(self):
        response = self.call("get", "/status")
        self.assertFalse(response.has_header("Access-Control-Allow-Origin"))
        self.assertIn("Origin", response["Vary"])
        self.assertIn("Origin", self.call("get", "/status", host="testserver")["Vary"])  # every response under the prefix, even a 404

    def test_preflight_from_allowed_origin(self):
        self.allow()
        response = self.call("options", "/orders", origin=ALLOWED, HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["Access-Control-Allow-Origin"], ALLOWED)
        self.assertIn("POST", response["Access-Control-Allow-Methods"])
        self.assertEqual(response["Access-Control-Allow-Headers"], "Content-Type")
        self.assertIn("Origin", response["Vary"])

    def test_preflight_and_post_from_other_origin_are_refused(self):
        self.allow()
        preflight = self.call("options", "/orders", origin=OTHER, HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
        self.assertFalse(preflight.has_header("Access-Control-Allow-Origin"))
        self.assertIn("Origin", preflight["Vary"])
        refused = self.place(origin=OTHER)
        self.assertEqual(refused.status_code, 403)
        self.assertFalse(refused.has_header("Access-Control-Allow-Origin"))
        self.assertEqual(Order.objects.count(), 0)

    def test_post_with_empty_allowlist_is_refused_for_any_origin(self):
        self.assertEqual(self.place(origin=ALLOWED).status_code, 403)

    def test_order_from_allowed_origin_echoes_it(self):
        self.allow()
        response = self.place(origin=ALLOWED)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response["Access-Control-Allow-Origin"], ALLOWED)
        self.assertIn("Origin", response["Vary"])
        self.assertEqual(response["Access-Control-Expose-Headers"], "Retry-After")

    def test_order_from_own_host_origin_is_allowed(self):
        self.assertEqual(self.place(origin=f"https://{self.host}").status_code, 201)

    def test_receipt_and_pay_follow_the_allowlist(self):
        self.provider()
        self.allow()
        token = self.place().json()["token"]
        ok = self.call("get", f"/orders/{token}", origin=ALLOWED)
        self.assertEqual((ok.status_code, ok["Access-Control-Allow-Origin"]), (200, ALLOWED))
        self.assertEqual(ok["Cache-Control"], "private, no-store")
        self.assertEqual(self.call("get", f"/orders/{token}", origin=OTHER).status_code, 403)
        paid = self.call("post", f"/orders/{token}/pay", {"return_url": "/x"}, origin=ALLOWED)
        self.assertEqual((paid.status_code, paid["Access-Control-Allow-Origin"]), (200, ALLOWED))
        self.assertEqual(self.call("post", f"/orders/{token}/pay", {"return_url": "/x"}, origin=OTHER).status_code, 403)

    def test_error_responses_carry_the_header(self):
        self.allow()
        settings = ShopSettings.current()
        settings.public_shop_open = False
        settings.save()
        closed = self.place(origin=ALLOWED)
        self.assertEqual((closed.status_code, closed["Access-Control-Allow-Origin"]), (409, ALLOWED))
        for _ in range(public_store.LIMITS["order"]):
            self.place(origin=ALLOWED, email=f"{uuid.uuid4().hex[:8]}@example.test")
        limited = self.place(origin=ALLOWED)
        self.assertEqual((limited.status_code, limited["Access-Control-Allow-Origin"]), (429, ALLOWED))

    def test_no_cors_header_on_platform_host(self):
        response = self.call("get", "/status", origin=ALLOWED, host="testserver")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.has_header("Access-Control-Allow-Origin"))

    # --- 4. settings ----------------------------------------------------------------------------------------------

    def test_embed_origins_are_normalised_and_deduped(self):
        response = self.staff({"embed_origins": ["https://WWW.Club.be/", "https://www.club.be", "https://shop.club.be:443", "http://localhost:3000", "  "]})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["embed_origins"], [ALLOWED, "https://shop.club.be", "http://localhost:3000"])
        self.assertEqual(ShopSettings.current().embed_origins, response.json()["embed_origins"])

    def test_embed_origins_rejected(self):
        for bad in ("https://club.be/shop", "http://club.be", "*", "https://user:pw@club.be", "club.be", "https://club.be?x=1", "https://club.be:abc"):
            response = self.staff({"embed_origins": [bad]})
            self.assertEqual(response.status_code, 422, bad)
            self.assertIn("embed_origins", response.json()["errors"], bad)
        self.assertEqual(ShopSettings.current().embed_origins, [])

    def test_more_than_ten_origins_rejected(self):
        response = self.staff({"embed_origins": [f"https://s{i}.club.be" for i in range(11)]})
        self.assertEqual(response.status_code, 422)
        self.assertIn("embed_origins", response.json()["errors"])
        self.assertEqual(self.staff({"embed_origins": [f"https://s{i}.club.be" for i in range(10)]}).status_code, 200)

    def test_embed_origins_can_be_cleared(self):
        self.allow()
        self.assertEqual(self.staff({"embed_origins": []}).json()["embed_origins"], [])

    def test_terms_url_must_be_a_web_address(self):
        refused = self.staff({"public_terms_url": "club.be/terms"})
        self.assertEqual(refused.status_code, 422)
        self.assertIn("public_terms_url", refused.json()["errors"])
        self.assertEqual(self.staff({"public_terms_url": " https://club.be/terms "}).json()["public_terms_url"], "https://club.be/terms")

    def test_expiry_days_zero_or_null_means_off(self):
        self.assertEqual(self.staff({"public_unpaid_expiry_days": 7}).json()["public_unpaid_expiry_days"], 7)
        self.assertIsNone(self.staff({"public_unpaid_expiry_days": 0}).json()["public_unpaid_expiry_days"])
        self.staff({"public_unpaid_expiry_days": 3})
        self.assertIsNone(self.staff({"public_unpaid_expiry_days": None}).json()["public_unpaid_expiry_days"])
        self.assertEqual(self.staff({"public_unpaid_expiry_days": 366}).status_code, 422)

    def test_settings_get_returns_the_fields(self):
        self.staff({"embed_origins": [ALLOWED], "public_unpaid_expiry_days": 5, "public_terms_url": "https://club.be/t"})
        got = Client().get("/api/v1/shop/settings", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=login_session(self.users["orders"])).json()
        connection.set_tenant(self.club)
        self.assertEqual((got["embed_origins"], got["public_unpaid_expiry_days"], got["public_terms_url"]), ([ALLOWED], 5, "https://club.be/t"))

    def test_international_hostnames_become_punycode_and_long_values_are_refused(self):
        self.assertEqual(embed.normalize_origin("https://bücher.example"), "https://xn--bcher-kva.example")
        with self.assertRaises(ValueError):
            embed.normalize_origin("https://" + "a" * 300 + ".be")
        self.assertEqual(self.staff({"embed_origins": ["https://bücher.example"]}).json()["embed_origins"], ["https://xn--bcher-kva.example"])
        self.assertEqual(self.staff({"embed_origins": ["https://" + "a" * 300 + ".be"]}).status_code, 422)

    def test_origin_helpers(self):
        self.assertEqual(embed.normalize_origin("HTTP://LocalHost:80/"), "http://localhost")
        self.assertFalse(embed.origin_allowed("not a url"))
        self.assertFalse(embed.origin_allowed(ALLOWED))

    # --- 5. return_url --------------------------------------------------------------------------------------------

    def test_return_url_on_allowed_origin_at_order_and_pay(self):
        self.provider()
        self.allow()
        placed = self.place(return_url=f"{ALLOWED}/thanks?x=1")
        self.assertEqual(placed.status_code, 201, placed.content)
        self.assertIn(f"return={ALLOWED}/thanks?x=1", placed.json()["payment_url"])
        pay = self.call("post", f"/orders/{placed.json()['token']}/pay", {"return_url": f"{ALLOWED}/back"})
        self.assertEqual(pay.status_code, 200, pay.content)
        self.assertIn(f"return={ALLOWED}/back", pay.json()["payment_url"])

    def test_return_url_on_other_origin_or_with_userinfo_is_refused(self):
        self.provider()
        self.allow()
        token = self.place().json()["token"]
        for bad in (f"{OTHER}/x", "https://user@www.club.be/x", "http://www.club.be/x", "https://www.club.be.evil.test/x"):
            refused = self.place(return_url=bad, email="x@example.test")
            self.assertEqual(refused.status_code, 422, bad)
            self.assertIn("return_url", refused.json()["errors"], bad)
            self.assertEqual(self.call("post", f"/orders/{token}/pay", {"return_url": bad}).status_code, 422, bad)

    def test_relative_return_url_still_resolves_on_the_club_host(self):
        self.provider()
        self.allow()
        payment_url = self.place(return_url="/store/thanks").json()["payment_url"]
        self.assertIn(f"return=http://{self.host}/store/thanks", payment_url)

    # --- 6. expiry ------------------------------------------------------------------------------------------------

    def expiry(self, days=7):
        settings = ShopSettings.current()
        settings.public_unpaid_expiry_days = days
        settings.save()

    def later(self, days=10):
        return timezone.now() + datetime.timedelta(days=days)

    def public_order(self, product=None):
        return Order.objects.get(pk=self.place(**({"product": product} if product else {})).json()["order_id"])

    def test_expiry_off_by_default(self):
        self.public_order()
        self.assertEqual(embed.expire_unpaid_public_orders(self.later(400)), 0)
        self.assertEqual(Order.objects.exclude(fulfillment_status=Order.FulfillmentStatus.CANCELLED).count(), 1)

    def test_expiry_cancels_old_unpaid_orders_and_returns_stock(self):
        stocked = self.merch("Stocked", show_in_public_store=True, inventory_managed=True)
        inventory.record_movement(stocked, None, 10, InventoryMovement.Reason.RECEIVED)
        order = self.public_order(stocked)
        self.assertEqual(inventory.stock_for(stocked), 8)
        self.expiry(7)
        self.assertEqual(embed.expire_unpaid_public_orders(self.later(10)), 1)
        order.refresh_from_db()
        self.assertEqual(order.fulfillment_status, Order.FulfillmentStatus.CANCELLED)
        self.assertEqual(inventory.stock_for(stocked), 10)
        self.assertEqual(embed.expire_unpaid_public_orders(self.later(10)), 0)
        self.assertEqual(inventory.stock_for(stocked), 10)

    def test_expiry_keeps_young_orders(self):
        order = self.public_order()
        self.expiry(7)
        self.assertEqual(embed.expire_unpaid_public_orders(self.later(3)), 0)
        order.refresh_from_db()
        self.assertNotEqual(order.fulfillment_status, Order.FulfillmentStatus.CANCELLED)

    def test_expiry_keeps_orders_with_a_confirmed_payment(self):
        order = self.public_order()
        Payment.objects.create(order=order, amount=Decimal("10.00"), method=Payment.PaymentMethod.ONLINE, status=Payment.PaymentStatus.CONFIRMED)
        self.expiry(7)
        self.assertEqual(embed.expire_unpaid_public_orders(self.later(10)), 0)

    def test_expiry_keeps_member_orders_and_cancelled_ones(self):
        member_order, _ = self.make_order(self.jersey)
        cancelled = self.public_order()
        from shop.services import orders

        orders.cancel(None, cancelled)
        self.expiry(7)
        self.assertEqual(embed.expire_unpaid_public_orders(self.later(10)), 0)
        member_order.refresh_from_db()
        self.assertNotEqual(member_order.fulfillment_status, Order.FulfillmentStatus.CANCELLED)

    def test_expiry_keeps_orders_staff_moved_on(self):
        order = self.public_order()
        Order.objects.filter(pk=order.pk).update(fulfillment_status=Order.FulfillmentStatus.READY_FOR_PICKUP)
        self.expiry(7)
        self.assertEqual(embed.expire_unpaid_public_orders(self.later(10)), 0)
        order.refresh_from_db()
        self.assertEqual(order.fulfillment_status, Order.FulfillmentStatus.READY_FOR_PICKUP)

    def test_expiry_grace_for_a_fresh_pending_online_payment(self):
        self.provider()
        order = self.public_order()
        self.assertEqual(order.payments.filter(status=Payment.PaymentStatus.PENDING, method=Payment.PaymentMethod.ONLINE).count(), 1)
        self.expiry(7)
        now = timezone.now() + datetime.timedelta(days=10)
        Payment.objects.filter(order=order).update(created=now - datetime.timedelta(hours=2))
        self.assertEqual(embed.expire_unpaid_public_orders(now), 0)
        Payment.objects.filter(order=order).update(created=now - datetime.timedelta(days=2))
        self.assertEqual(embed.expire_unpaid_public_orders(now), 1)
        order.refresh_from_db()
        self.assertEqual(order.fulfillment_status, Order.FulfillmentStatus.CANCELLED)

    def test_expiry_skips_orders_with_customised_items_in_production(self):
        product = self.merch("Custom", show_in_public_store=True, personalization_enabled=True)
        line = {"product_id": str(product.pk), "quantity": 1, "unit_price": "40.00", "personalization_name": "PAT"}
        order = Order.objects.get(pk=self.call("post", "/orders", {**self.payload(), "lines": [line]}).json()["order_id"])
        order.lines.update(production_status="ordered")
        self.expiry(7)
        self.assertEqual(embed.expire_unpaid_public_orders(self.later(10)), 0)

    # --- 7. checkout paths ----------------------------------------------------------------------------------------

    def personalized(self, enabled, **line_extra):
        product = self.merch("Custom", show_in_public_store=True, personalization_enabled=enabled)
        line = {"product_id": str(product.pk), "quantity": 1, "unit_price": "40.00", **line_extra}
        return self.call("post", "/orders", {**self.payload(), "lines": [line]})

    def test_personalization_rejected_when_disabled(self):
        response = self.personalized(False, personalization_name="PAT")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(Order.objects.count(), 0)

    def test_personalization_accepted_when_enabled(self):
        response = self.personalized(True, personalization_name="PAT", personalization_number="7")
        self.assertEqual(response.status_code, 201, response.content)
        line = Order.objects.get().lines.get()
        self.assertEqual((line.personalization_name, line.personalization_number), ("PAT", "7"))

    def test_personalization_length_limits(self):
        self.assertEqual(self.personalized(True, personalization_name="x" * 101).status_code, 422)
        self.assertEqual(self.personalized(True, personalization_number="1" * 21).status_code, 422)
        self.assertEqual(self.personalized(True, personalization_name="x" * 100, personalization_number="1" * 20).status_code, 201)

    def test_valid_discount_applies_to_the_total(self):
        Discount.objects.create(name="Ten", code="TEN", discount_amount=Decimal("10"))
        body = self.place(discount_code="TEN").json()
        self.assertEqual(body["total"], "72.00")
        self.assertEqual(Order.objects.get().total, Decimal("72.00"))

    def test_closed_store_replays_existing_checkout_but_refuses_new(self):
        payload = self.payload()
        first = self.call("post", "/orders", payload)
        settings = ShopSettings.current()
        settings.public_shop_open = False
        settings.save()
        replay = self.call("post", "/orders", payload)
        self.assertEqual((replay.status_code, replay.json()), (201, first.json()))
        fresh = self.place()
        self.assertEqual((fresh.status_code, fresh.json()["code"]), (409, "store_closed"))

    def test_pay_endpoint_throttle(self):
        self.provider()
        token = self.place().json()["token"]
        for _ in range(public_store.LIMITS["pay"]):
            self.assertEqual(self.call("post", f"/orders/{token}/pay", {"return_url": "/x"}).status_code, 200)
        limited = self.call("post", f"/orders/{token}/pay", {"return_url": "/x"})
        self.assertEqual((limited.status_code, limited.json()["code"]), (429, "rate_limited"))

    def test_pay_on_cancelled_order(self):
        self.provider()
        token = self.place().json()["token"]
        from shop.services import orders

        orders.cancel(None, Order.objects.get())
        response = self.call("post", f"/orders/{token}/pay", {"return_url": "/x"})
        self.assertEqual((response.status_code, response.json()["code"]), (409, "order_cancelled"))

    def test_provider_failure_at_order_time_leaves_no_payment_url(self):
        self.provider()
        for error in (Invalid("boom"), Conflict("boom")):
            with mock.patch.object(payments, "create_payment_link", side_effect=error):
                response = self.place(email=f"{type(error).__name__}@example.test")
            self.assertEqual(response.status_code, 201, response.content)
            self.assertIsNone(response.json()["payment_url"])
        self.assertEqual(Order.objects.count(), 2)

    def test_free_order_has_no_payment_url(self):
        self.provider()
        free = self.merch("Free", price="0.00", show_in_public_store=True)
        response = self.call("post", "/orders", self.payload(free))
        self.assertEqual((response.status_code, response.json()["total"], response.json()["payment_url"]), (201, "0.00", None))
        token = response.json()["token"]
        pay = self.call("post", f"/orders/{token}/pay", {"return_url": "/x"})
        self.assertEqual(pay.status_code, 409, pay.content)
