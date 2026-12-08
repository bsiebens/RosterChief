"""Member catalogue, checkout, and order receipts on the club app."""

import datetime
import uuid

from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponse
from ninja import Field, Query, Router, Schema
from ninja.errors import HttpError

from api.auth import CookieAuth, TokenAuth
from api.routers.portal import _people, _viewer
from api.routers.shop_catalog import _item, _levels, _variant
from api.schemas_shop_catalog import OrderingWindow
from api.schemas_shop_orders import Money, MoneyIn
from members.models import Member
from shop.models import Order, OrderLine, Product
from shop.services import catalog, invoices, orders, payments
from shop.services import checkout as checkout_svc
from shop.settings_models import ShopSettings

router = Router(auth=[TokenAuth(door=False), CookieAuth(door=False)])


class ProductOption(Schema):
    id: uuid.UUID
    name: str
    effective_price: Money
    in_stock: bool


class ProductFile(Schema):
    title: str
    url: str


class ShopProduct(Schema):
    id: uuid.UUID
    name: str
    category: str
    description: str
    image_url: str | None
    price: Money
    in_stock: bool
    next_ordering_window: OrderingWindow | None
    personalization_enabled: bool
    variants: list[ProductOption]
    files: list[ProductFile]


class Person(Schema):
    id: uuid.UUID
    name: str


class Catalog(Schema):
    viewer_id: uuid.UUID
    people: list[Person]
    open: bool
    closed_message: str
    payment_instructions: str
    products: list[ShopProduct]


class CheckoutLine(Schema):
    product_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    beneficiary_id: uuid.UUID | None = None
    quantity: int = Field(ge=1, le=orders.MAX_QUANTITY)
    unit_price: MoneyIn
    ordering_deadline: datetime.date | None = None
    estimated_delivery: datetime.date | None = None
    personalization_name: str = Field("", max_length=100)
    personalization_number: str = Field("", max_length=20)


class Checkout(Schema):
    checkout_id: uuid.UUID
    lines: list[CheckoutLine] = Field(min_length=1, max_length=100)
    discount_code: str = Field("", max_length=255)


class ReceiptLine(Schema):
    id: uuid.UUID
    name: str
    variant: str
    quantity: int
    amount: Money


class ReceiptDiscount(Schema):
    description: str
    amount: Money


class Receipt(Schema):
    id: uuid.UUID
    number: str
    created: datetime.datetime
    fulfillment_status: str
    payment_status: str
    pickup_instructions: str
    invoice_number: str | None
    lines: list[ReceiptLine]
    discounts: list[ReceiptDiscount]
    total: Money
    due: Money


class OrderHistory(Schema):
    results: list[Receipt]
    more: bool


def _buyer(request):
    buyer = _viewer(request)
    if not request.features.has("shop"):
        raise HttpError(404, "Not found.")
    return buyer


def _shop_product(product) -> bool:
    return product.is_active and product.is_public and product.product_type != Product.ProductType.MEMBERSHIP


def shop_products(queryset) -> list[dict]:
    """The catalogue rows (``ShopProduct``) for ``queryset``; shared with the public web store."""
    items = list(queryset)
    levels = _levels(items)
    return [
        {
            **_item(product, levels), "category": product.category.name if product.category else "",
            "variants": [_variant(variant, levels) for variant in product.variants.all() if variant.is_active],
            "files": [{"title": file.title or file.name, "url": file.file.url} for file in product.attachments.all()],
        }
        for product in items
    ]  # fmt: skip


@router.get("", response=Catalog, operation_id="portal_shop_catalog")
def shop_catalog(request):
    buyer = _buyer(request)
    settings = ShopSettings.current()
    products = shop_products(catalog.products_queryset().filter(is_active=True, is_public=True).exclude(product_type=Product.ProductType.MEMBERSHIP)) if settings.shop_open else []
    return {
        "viewer_id": buyer.pk,
        "people": [{"id": person.pk, "name": str(person)} for person in _people(buyer).values()],
        "open": settings.shop_open,
        "closed_message": settings.closed_message,
        "payment_instructions": request.tenant.payment_instructions,
        "products": products,
    }


def _orders(buyer):
    return Order.objects.filter(purchaser=buyer, kind=Order.Kind.SHOP, public_token__isnull=True).select_related("invoice").prefetch_related(
        Prefetch("lines", queryset=OrderLine.objects.select_related("product", "variant")), "applied_discounts"
    ).order_by("-created", "-id")


def _invoice(order):
    """The order's invoice as far as the buyer is concerned: none while it is held."""
    invoice = getattr(order, "invoice", None)
    return None if invoice is None or invoice.held else invoice


def _receipt(order) -> dict:
    invoice = _invoice(order)
    return {
        "id": order.pk, "number": order.number, "created": order.created, "fulfillment_status": orders.member_status(order), "payment_status": order.payment_status,
        "pickup_instructions": order.pickup_instructions, "invoice_number": invoice.number if invoice else None, "total": order.total, "due": payments.amount_due(order),
        "lines": [{"id": line.pk, "name": line.product.name, "variant": line.variant.name if line.variant else "", "quantity": line.quantity, "amount": line.line_total} for line in order.lines.all()],
        "discounts": [{"description": line.description, "amount": line.amount} for line in order.applied_discounts.all()],
    }  # fmt: skip


@router.get("/orders", response=OrderHistory, operation_id="portal_shop_orders")
def order_history(request, offset: int = Query(0, ge=0), limit: int = Query(15, ge=1, le=50)):
    rows = list(_orders(_buyer(request))[offset : offset + limit + 1])
    return {"results": [_receipt(row) for row in rows[:limit]], "more": len(rows) > limit}


@router.post("/orders", response={201: Receipt}, operation_id="portal_shop_checkout")
@transaction.atomic
def checkout(request, payload: Checkout):
    buyer = _buyer(request)
    # A retry uses the same order ID. The purchaser lock makes checking and placing it a single operation.
    order_id = uuid.uuid5(uuid.NAMESPACE_URL, f"rosterchief:shop-checkout:{buyer.pk}:{payload.checkout_id}")
    Member.objects.select_for_update(no_key=True).get(pk=buyer.pk)
    existing = _orders(buyer).filter(pk=order_id).first()
    if existing is not None:
        return 201, _receipt(existing)
    orders.ensure_shop_open()
    people = _people(buyer)
    try:
        order = checkout_svc.place_order(
            request.user, purchaser=buyer, lines=payload.lines, discount_code=payload.discount_code, order_id=order_id, product_ok=_shop_product, people=people,
            attempt_keys=[f"portal-shop:discount:{request.tenant.pk}:{buyer.pk}"],
        )  # fmt: skip
    except checkout_svc.TooManyCodeAttempts:
        raise HttpError(429, "Too many invalid discount codes. Try again in a few minutes.") from None
    return 201, _receipt(_orders(buyer).get(pk=order.pk))


@router.get("/orders/{order_id}/invoice.pdf", operation_id="portal_shop_invoice")
def invoice_pdf(request, order_id: uuid.UUID):
    order = _orders(_buyer(request)).filter(pk=order_id).first()
    invoice = _invoice(order) if order is not None else None
    if invoice is None:
        raise HttpError(404, "Not found.")
    try:
        pdf = invoices.render_pdf(invoice)
    except invoices.PDFUnavailable:
        raise HttpError(503, "PDF rendering is not available.") from None
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{invoice.number}.pdf"'
    response["Cache-Control"] = "private, no-store"
    return response
