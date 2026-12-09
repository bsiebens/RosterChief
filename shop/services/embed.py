"""The public store on other websites: which origins may order (``ShopSettings.embed_origins``) and the expiry of unpaid public orders.

Reading the store (status, products) is open to every website; placing an order, paying, looking an order up and sending the buyer back
to a page of the website only work for origins the club listed."""

import datetime
import logging
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone

from formbuilder.services.management import Conflict
from members.services.errors import Invalid
from shop.models import Order, Payment
from shop.settings_models import ShopSettings

MAX_ORIGINS = 10
MAX_ORIGIN_LENGTH = 300
PAYMENT_GRACE = datetime.timedelta(days=1)
log = logging.getLogger(__name__)
LOCAL_HOSTS = ("localhost", "127.0.0.1")


def normalize_origin(value: str) -> str:
    """``https://Www.MyClub.be/`` -> ``https://www.myclub.be``. Only an origin: https (http for localhost), a host, an optional port; no path,
    query, fragment or login. Raises ``ValueError`` with the reason."""
    if len(value or "") > MAX_ORIGIN_LENGTH:
        raise ValueError("That address is too long.")
    parts = urlsplit((value or "").strip())
    host = (parts.hostname or "").lower()
    try:
        host = host.encode("idna").decode()  # browsers send the punycode form of an international name
    except UnicodeError:
        raise ValueError("The website name is not valid.") from None
    if parts.scheme not in ("http", "https") or not host:
        raise ValueError("Enter the address of the website, such as https://www.myclub.be.")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ValueError("Enter only the address of the website, without a page, login or parameters.")
    if parts.scheme == "http" and host not in LOCAL_HOSTS and not host.endswith(".localhost"):
        raise ValueError("Use https:// (http is only allowed for localhost).")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("The port is not valid.") from None
    default = 443 if parts.scheme == "https" else 80
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")


def clean_origins(values) -> list[str]:
    """The normalised, de-duplicated list, or ``Invalid`` keyed by the ``embed_origins`` field."""
    cleaned, errors = [], []
    for raw in values or []:
        if not str(raw).strip():
            continue
        try:
            origin = normalize_origin(str(raw))
        except ValueError as error:
            errors.append(f"{raw}: {error}")
            continue
        if origin not in cleaned:
            cleaned.append(origin)
    if len(cleaned) > MAX_ORIGINS:
        errors.append(f"At most {MAX_ORIGINS} websites.")
    if errors:
        raise Invalid("Check the websites.", {"embed_origins": errors})
    return cleaned


def allowed_origins() -> set[str]:
    settings = ShopSettings.objects.order_by("created").first()
    return set(settings.embed_origins or []) if settings else set()


def origin_allowed(origin: str) -> bool:
    try:
        return normalize_origin(origin) in allowed_origins()
    except ValueError:
        return False


def expire_unpaid_public_orders(now: datetime.datetime | None = None) -> int:
    """Cancel the public orders nobody paid for within ``public_unpaid_expiry_days`` (stock goes back, the buyer is told). Left alone: orders with
    any confirmed payment, ones staff already moved on (ready, delivered, cancelled), ones with an online payment started in the last day (the
    buyer may be at the provider right now) and ones with customised items already with the supplier. Every order is checked again under its lock,
    so a payment that lands during the run wins. Returns how many were cancelled."""
    from shop.services import orders

    settings = ShopSettings.objects.order_by("created").first()
    if settings is None or not settings.public_unpaid_expiry_days:
        return 0
    now = now or timezone.now()
    cutoff = now - datetime.timedelta(days=settings.public_unpaid_expiry_days)
    candidates = list(
        Order.objects.filter(public_token__isnull=False, kind=Order.Kind.SHOP, payment_status=Order.PaymentStatus.PENDING, fulfillment_status=Order.FulfillmentStatus.NOT_READY, created__lt=cutoff)
        .exclude(payments__status=Payment.PaymentStatus.CONFIRMED)
        .values_list("pk", flat=True)
        .distinct()
    )  # fmt: skip
    cancelled = 0
    for pk in candidates:
        try:
            with transaction.atomic():
                order = Order.objects.select_for_update().get(pk=pk)
                if order.payment_status != Order.PaymentStatus.PENDING or order.fulfillment_status != Order.FulfillmentStatus.NOT_READY:
                    continue
                payments = order.payments.all()
                if payments.filter(status=Payment.PaymentStatus.CONFIRMED).exists():
                    continue
                if payments.filter(status=Payment.PaymentStatus.PENDING, method=Payment.PaymentMethod.ONLINE, created__gte=now - PAYMENT_GRACE).exists():
                    continue
                orders.cancel(None, order)
            cancelled += 1
        except Conflict:  # customised items already with the supplier: staff decide
            continue
        except Exception:
            log.exception("Could not expire public order %s", pk)
    return cancelled
