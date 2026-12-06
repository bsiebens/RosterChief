"""``/public/store``: the club's public web store, no login. Products flagged ``show_in_public_store`` can be ordered by anyone with a name and
an email address; the buyer becomes a login-less ``Member`` (``payers.external_payer``) and gets an unguessable order ``token`` to look the order up
and pay it later. It is independent of the members' shop switch (``ShopSettings.shop_open``): the store has its own ``public_shop_open``.

Contract: unknown club host / the platform host / a club without the ``shop`` feature answer 404 (as does an unknown order token).
409 ``store_closed`` (the store is closed), ``cart_changed`` (a price, ordering deadline or delivery estimate moved), ``insufficient_stock``,
``no_provider`` / ``already_paid`` (pay endpoint). 422 ``{detail, code, errors}`` for invalid carts, unknown products, bad discount codes or a
``return_url`` that is neither a relative path nor on the club's own host. 429 ``rate_limited`` + ``Retry-After`` when a client address (or an
email address, or wrong discount codes) is over its limit. A filled hidden ``website`` field is a honeypot: a fake 201 and nothing is saved.
Posting the same ``checkout_id`` again returns the original order (idempotent)."""

import datetime
import secrets
import uuid
from decimal import Decimal
from urllib.parse import urlsplit

from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django_tenants.utils import get_public_schema_name
from ninja import Field, Router, Schema
from ninja.errors import HttpError

from api.routers.portal_shop import ShopProduct, shop_products
from api.routers.public_registration import _address, _count, _too_many
from api.schemas_shop_orders import Money, MoneyIn
from formbuilder.services.management import Conflict
from members.services.errors import Invalid
from shop.models import Order, OrderLine, Payment, Product
from shop.services import catalog, checkout, orders, payers, payments
from shop.settings_models import ShopSettings

router = Router()

WINDOW = 600
LIMITS = {"catalog": 240, "order": 20, "lookup": 120, "pay": 20}
PER_EMAIL = 5
EMAIL_WINDOW = 3600
TOKEN_BYTES = 32


class StoreOut(Schema):
    open: bool
    closed_message: str
    payment_instructions: str
    products: list[ShopProduct]


class StoreLine(Schema):
    product_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    quantity: int = Field(ge=1, le=orders.MAX_QUANTITY)
    unit_price: MoneyIn
    ordering_deadline: datetime.date | None = None
    estimated_delivery: datetime.date | None = None
    personalization_name: str = Field("", max_length=100)
    personalization_number: str = Field("", max_length=20)


class StoreCheckout(Schema):
    checkout_id: uuid.UUID
    name: str = Field(max_length=150)
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    lines: list[StoreLine] = Field(min_length=1, max_length=100)
    discount_code: str = Field("", max_length=255)
    #: Where the payment provider sends the buyer back: a path on this site or a URL on the club's own host.
    return_url: str = Field("", max_length=2000)
    #: Honeypot: real visitors never see this field, bots fill it.
    website: str = Field("", max_length=2000)


class StoreOrderOut(Schema):
    order_id: uuid.UUID
    number: str
    total: Money
    token: str
    payment_url: str | None


class StoreLineOut(Schema):
    name: str
    variant: str
    quantity: int
    amount: Money


class StoreReceiptOut(Schema):
    number: str
    total: Money
    payment_status: str
    fulfillment_status: str
    lines: list[StoreLineOut]
    payment_url: str | None
    created: datetime.datetime


class PayIn(Schema):
    return_url: str = Field("", max_length=2000)


class PayOut(Schema):
    payment_url: str


def _club_with_shop(request):
    if request.tenant.schema_name == get_public_schema_name() or not request.features.has("shop"):
        raise HttpError(404, "Not found.")


def _throttle(request, kind: str, email: str = ""):
    """``None`` while allowed, else the 429 response. Counted per client address; order posts also per email address."""
    schema = request.tenant.schema_name
    if not _count(f"public-store:{kind}:{schema}:{_address(request)}", LIMITS[kind], WINDOW):
        return _too_many(WINDOW)
    if email and not _count(f"public-store:email:{schema}:{email.lower()}", PER_EMAIL, EMAIL_WINDOW):
        return _too_many(EMAIL_WINDOW)
    return None


def _store_product(product) -> bool:
    return product.is_active and product.is_public and product.show_in_public_store and product.product_type == Product.ProductType.MERCHANDISE


def _return_url(request, value: str) -> str:
    """An absolute URL for the provider: a relative path ("/store/thanks") is resolved on this host; an absolute URL must be on this host."""
    value = (value or "").strip()
    if not value:
        return request.build_absolute_uri("/")
    parts = urlsplit(value)
    if not parts.scheme and not parts.netloc and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return request.build_absolute_uri(value)
    if parts.scheme in ("http", "https") and parts.netloc.lower() == request.get_host().lower():
        return value
    raise Invalid("Invalid return address.", {"return_url": ["Use a path on this site or an address on the club's own site."]})


def _orders():
    return Order.objects.filter(public_token__isnull=False, kind=Order.Kind.SHOP).prefetch_related(Prefetch("lines", queryset=OrderLine.objects.select_related("product", "variant")))


def _pending_url(order) -> str | None:
    if order.payment_status == Order.PaymentStatus.PAID or order.fulfillment_status == Order.FulfillmentStatus.CANCELLED:
        return None
    payment = order.payments.filter(status=Payment.PaymentStatus.PENDING, method=Payment.PaymentMethod.ONLINE).exclude(payment_url="").order_by("-created").first()
    return payment.payment_url if payment else None


def _link(order, return_url: str) -> str | None:
    """A payment link when a provider is configured and something is due; a provider failure leaves the order without one (pay later)."""
    if payments.active_provider()[0] is None or payments.amount_due(order) <= 0:
        return None
    try:
        return payments.create_payment_link(order, return_url=return_url).payment_url
    except (Conflict, Invalid):
        return None


def _result(order, payment_url) -> dict:
    return {"order_id": order.pk, "number": order.number, "total": order.total, "token": order.public_token, "payment_url": payment_url}


@router.get("", auth=None, response=StoreOut, summary="The public web store", operation_id="public_store_catalog")
def get_store(request):
    """``open`` follows ``public_shop_open`` only; while closed ``products`` is empty and ``closed_message`` explains. Only active, public
    merchandise flagged for the store is listed, in the same shape as the member catalogue (no viewer, people or recipients)."""
    _club_with_shop(request)
    if (wait := _throttle(request, "catalog")) is not None:
        return wait
    settings = ShopSettings.current()
    queryset = catalog.products_queryset().filter(is_active=True, is_public=True, show_in_public_store=True, product_type=Product.ProductType.MERCHANDISE)
    return {
        "open": settings.public_shop_open, "closed_message": settings.public_closed_message, "payment_instructions": request.tenant.payment_instructions,
        "products": shop_products(queryset) if settings.public_shop_open else [],
    }  # fmt: skip


@router.post("/orders", auth=None, response={201: StoreOrderOut}, summary="Place an order without an account", operation_id="public_store_checkout")
def place(request, payload: StoreCheckout):
    """Idempotent on ``checkout_id``. ``payment_url`` is set when the club has an online payment provider and something is due."""
    _club_with_shop(request)
    if (wait := _throttle(request, "order", payload.email)) is not None:
        return wait
    if payload.website.strip():  # honeypot: look successful, save nothing
        return 201, {"order_id": uuid.uuid4(), "number": "", "total": Decimal("0.00"), "token": secrets.token_urlsafe(TOKEN_BYTES), "payment_url": None}
    schema = request.tenant.schema_name
    order_id = uuid.uuid5(uuid.NAMESPACE_URL, f"rosterchief:public-store-checkout:{schema}:{payload.checkout_id}")
    existing = _orders().filter(pk=order_id).first()
    if existing is not None:
        return 201, _result(existing, _pending_url(existing))
    if not ShopSettings.current().public_shop_open:
        raise Conflict(ShopSettings.current().public_closed_message or "The store is closed.", code="store_closed")
    return_url = _return_url(request, payload.return_url)
    keys = [f"public-store:discount:{schema}:{_address(request)}", f"public-store:discount:{schema}:{payload.email.lower()}"]
    try:
        with transaction.atomic():
            purchaser = payers.external_payer(payload.name, payload.email, fallback_name=payload.email)
            order = checkout.place_order(
                None, purchaser=purchaser, lines=payload.lines, discount_code=payload.discount_code, order_id=order_id, product_ok=_store_product, attempt_keys=keys,
            )  # fmt: skip
            order.public_token = secrets.token_urlsafe(TOKEN_BYTES)
            order.save(update_fields=["public_token"])
    except checkout.TooManyCodeAttempts:
        return _too_many(checkout.WRONG_CODE_WINDOW)
    except IntegrityError:  # the same checkout posted twice at once: the other request won
        existing = _orders().filter(pk=order_id).first()
        if existing is None:
            raise
        return 201, _result(existing, _pending_url(existing))
    return 201, _result(order, _link(order, return_url))


def _find(request, token: str) -> Order:
    order = _orders().filter(public_token=token).first() if 20 <= len(token) <= 64 else None
    if order is None:
        raise HttpError(404, "Not found.")
    return order


@router.get("/orders/{token}", auth=None, response=StoreReceiptOut, summary="Look up an order by its token", operation_id="public_store_order")
def get_order(request, token: str):
    _club_with_shop(request)
    if (wait := _throttle(request, "lookup")) is not None:
        return wait
    order = _find(request, token)
    return {
        "number": order.number, "total": order.total, "payment_status": order.payment_status, "fulfillment_status": orders.member_status(order), "created": order.created,
        "lines": [{"name": line.product.name, "variant": line.variant.name if line.variant else "", "quantity": line.quantity, "amount": line.line_total} for line in order.lines.all()],
        "payment_url": _pending_url(order),
    }  # fmt: skip


@router.post("/orders/{token}/pay", auth=None, response=PayOut, summary="Start an online payment for an order", operation_id="public_store_order_pay")
def pay(request, token: str, payload: PayIn):
    """409 ``no_provider`` (the club takes no online payments), ``already_paid`` (nothing is due), ``order_cancelled``."""
    _club_with_shop(request)
    if (wait := _throttle(request, "pay")) is not None:
        return wait
    order = _find(request, token)
    return_url = _return_url(request, payload.return_url)
    if payments.active_provider()[0] is None:
        raise Conflict("Online payment is not available.", code="no_provider")
    if order.fulfillment_status != Order.FulfillmentStatus.CANCELLED and payments.amount_due(order) <= 0:
        raise Conflict("This order is already paid.", code="already_paid")
    return {"payment_url": payments.create_payment_link(order, return_url=return_url).payment_url}
