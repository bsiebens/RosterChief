"""The staff API for orders billed to someone outside the club: ``Order.purchaser`` is empty, ``payer_name`` / ``payer_email`` say who it is."""

from decimal import Decimal

from api.tests_charges import FINE, ChargesBase
from members.models import Member
from shop.models import Order

OUTSIDER = {"name": "Chris Outsider", "email": "chris@outside.test"}
PARTY = {"id": None, "name": "Chris Outsider"}


class OutsidePayerChargeApiTests(ChargesBase):
    def outside_draft(self):
        r = self.call("post", "/finance/charges", data={"payer": OUTSIDER, "lines": [FINE]})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_a_charge_for_an_outsider_makes_no_member_and_is_listed_and_searchable(self):
        before = Member.objects.count()
        charge = self.outside_draft()
        self.assertEqual(Member.objects.count(), before)
        self.assertEqual((charge["member"], charge["recipient_email"]), (PARTY, OUTSIDER["email"]))
        for path in ("/finance/charges?q=outsider", "/finance/invoices?type=charge&q=outsider"):
            r = self.call("get", path)
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual([row["member"] for row in r.json()["results"]], [PARTY], path)

    def test_editing_a_draft_keeps_changes_or_replaces_the_payer(self):
        url = f"/finance/charges/{self.outside_draft()['id']}"
        self.assertEqual(self.call("put", url, data={"notes": "kept"}).json()["member"], PARTY)
        changed = self.call("put", url, data={"payer": {"name": "Sam Sponsor", "email": "sam@outside.test"}}).json()
        self.assertEqual((changed["member"], changed["recipient_email"]), ({"id": None, "name": "Sam Sponsor"}, "sam@outside.test"))
        self.assertEqual(self.call("put", url, data={"payer": {"name": "X", "email": "nope"}}).status_code, 422)
        member = self.call("put", url, data={"member_id": str(self.buyer.pk)}).json()
        self.assertEqual(member["member"]["id"], str(self.buyer.pk))
        order = Order.objects.get(pk=member["id"])
        self.assertEqual((order.payer_name, order.payer_email), ("", ""))

    def test_an_address_of_a_member_links_the_member(self):
        r = self.call("post", "/finance/charges", data={"payer": {"name": "Someone", "email": "BEA@shop.test"}, "lines": [FINE]})
        self.assertEqual(r.json()["member"]["id"], str(self.buyer.pk))


class OutsidePayerShopApiTests(ChargesBase):
    def outside_order(self, **kw):
        product = self.merch(name="Scarf", inventory_managed=False)
        order, _line = self.make_order(product)
        Order.objects.filter(pk=order.pk).update(purchaser=None, payer_name=OUTSIDER["name"], payer_email=OUTSIDER["email"], total=Decimal("40"), **kw)
        return Order.objects.get(pk=order.pk)

    def get(self, path):
        r = self.call("get", path, who="owner")
        self.assertEqual(r.status_code, 200, (path, r.content))
        return r.json()

    def test_orders_and_production_show_the_outsider(self):
        order = self.outside_order()
        self.assertEqual([o["purchaser"] for o in self.get("/shop/orders?q=outsider")["results"]], [PARTY])
        self.assertEqual(self.get(f"/shop/orders/{order.pk}")["purchaser"], PARTY)
        self.assertEqual([ln["purchaser"] for ln in self.get("/shop/production/lines")["results"]], [PARTY])

    def test_the_delivery_desk_shows_and_finds_the_outsider(self):
        self.outside_order(fulfillment_status=Order.FulfillmentStatus.READY_FOR_PICKUP)
        self.assertEqual([o["purchaser"] for o in self.get("/shop/delivery?q=outsider")["orders"]], [PARTY])
