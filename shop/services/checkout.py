"""Checkout validation shared by the member portal (``/portal/shop``) and the public web store (``/public/store``): the cart the buyer saw
(prices, ordering deadlines, delivery estimates) must still be what the shop sells, then the order is placed through ``orders.create_order``."""

from decimal import Decimal

from django.core.cache import cache

from formbuilder.services.management import Conflict
from members.services.errors import Invalid
from shop.models import Order, ProductVariant
from shop.services import catalog, inventory, orders
from shop.services.payers import Payer

MAX_SUBTOTAL = Decimal("99999999.99")
WRONG_CODE_LIMIT = 10
WRONG_CODE_WINDOW = 900


class TooManyCodeAttempts(Exception):
    """Too many wrong discount codes from this buyer; the caller answers 429."""


def discount_attempts_exhausted(keys) -> bool:
    return any(cache.get(key, 0) >= WRONG_CODE_LIMIT for key in keys)


def _count_wrong_code(key: str) -> None:
    if not cache.add(key, 1, WRONG_CODE_WINDOW):
        try:
            cache.incr(key)
        except ValueError:
            cache.add(key, 1, WRONG_CODE_WINDOW)


def build_specs(lines, *, product_ok, people: dict | None = None) -> list[orders.LineSpec]:
    """Validate the cart ``lines`` (objects with ``product_id``, ``variant_id``, ``quantity``, ``unit_price``, ``ordering_deadline``,
    ``estimated_delivery``, personalization fields and optionally ``beneficiary_id``) under row locks. ``product_ok`` says which products
    this storefront sells; ``people`` maps the ids of allowed recipients (none: no recipients). 422 for an unavailable product / recipient,
    409 ``cart_changed`` when a price, deadline or delivery estimate moved, 422 when the subtotal is absurd."""
    products = {product.pk: product for product in inventory.lock_products({line.product_id for line in lines}) if product_ok(product)}
    variants = ProductVariant.objects.select_for_update().filter(product_id__in=products, pk__in={line.variant_id for line in lines if line.variant_id}).in_bulk()
    people = people or {}
    specs = []
    for index, line in enumerate(lines):
        product = products.get(line.product_id)
        variant = variants.get(line.variant_id)
        key = f"lines.{index}"
        if product is None or (line.variant_id and (variant is None or not variant.is_active or variant.product_id != product.pk)):
            raise Invalid("This product or option is no longer available.", {key: ["Remove this line or choose a different option."]})
        beneficiary_id = getattr(line, "beneficiary_id", None)
        if beneficiary_id and beneficiary_id not in people:
            raise Invalid("Unknown recipient.", {key: ["Choose a recipient from your family."]})
        window = catalog.next_ordering_window(product)
        if (window or {}).get("deadline") != (line.ordering_deadline.isoformat() if line.ordering_deadline else None) or (
            (window or {}).get("estimated_delivery") != (line.estimated_delivery.isoformat() if line.estimated_delivery else None)
        ):
            raise Conflict("An ordering deadline or delivery estimate changed. Review the cart before ordering.", code="cart_changed")
        spec = orders.LineSpec(product, variant, line.quantity, people.get(beneficiary_id), None, line.personalization_number.strip(), line.personalization_name.strip())
        if orders._price(spec) != line.unit_price:
            raise Conflict("A price changed. Review the cart before ordering.", code="cart_changed")
        specs.append(spec)
    if sum((orders._price(spec) * spec.quantity for spec in specs), Decimal("0.00")) > MAX_SUBTOTAL:
        raise Invalid("This order is too large.", {"lines": ["Split these items into smaller orders."]})
    return specs


def place_order(actor, *, purchaser=None, payer: Payer | None = None, lines, discount_code: str, order_id, product_ok, people: dict | None = None, attempt_keys=()) -> Order:
    """Validate the cart and create the order (call inside a transaction). A wrong discount code is counted on every key of ``attempt_keys``
    (cache counters); once one reached the limit ``TooManyCodeAttempts`` is raised before a code is even tried."""
    discount_code = discount_code.strip()
    if discount_code and discount_attempts_exhausted(attempt_keys):
        raise TooManyCodeAttempts
    specs = build_specs(lines, product_ok=product_ok, people=people)
    try:
        return orders.create_order(actor, purchaser=purchaser, payer=payer, specs=specs, discount_code=discount_code, order_id=order_id)
    except Invalid as error:
        if "discount_code" not in error.errors:
            raise
        for key in attempt_keys:
            _count_wrong_code(key)
        raise Invalid("This discount code isn't valid.", {"discount_code": ["This discount code isn't valid."]}) from error
