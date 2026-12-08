"""Changing the number of an invoice a club sent, for clubs that keep their invoicing in another system (``Club.invoices_external``).
Without that flag a number is fixed once given.
At such a club a new invoice is also *held*: nothing about it reaches the member until staff send it (``release_*``). Covers shop invoices (shop orders and charges, which includes sponsor and tournament
invoices) and registration invoices; the platform's own invoices to a club (``billing``) are not touched. Permissions are the caller's."""

import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from events.services.attendance import current_club
from formbuilder.services.management import Conflict
from members.services import audit
from members.services.errors import Invalid
from registration.models import RegistrationBatch
from registration.services import invoicing, notifications
from shop.models import Invoice, Order
from shop.services import invoices
from shop.services import notifications as shop_notifications


def externally_managed() -> bool:
    club = current_club()
    return bool(club and club.invoices_external)


def _invalid(message: str) -> Invalid:
    return Invalid(message, {"number": [message]})


def _clean(value: str, max_length: int) -> str:
    value = (value or "").strip()
    if not value:
        raise _invalid("Enter an invoice number.")
    if len(value) > max_length:
        raise _invalid(f"Use at most {max_length} characters.")
    # The number ends up in download and attachment file names.
    if not value.isprintable() or '"' in value or "\\" in value:
        raise _invalid("Quotes, backslashes and line breaks are not allowed.")
    return value


def _change(actor, target, field: str, value: str) -> bool:
    """Write the new number on the locked ``target``; False when it already had it."""
    if not externally_managed():
        raise Conflict("Invoice numbers of this club are fixed.", code="numbering_not_external")
    old = getattr(target, field)
    value = _clean(value, target._meta.get_field(field).max_length)
    if value == old:
        return False
    shop = Invoice.objects.exclude(pk=target.pk).filter(number=value)
    registration = RegistrationBatch.objects.exclude(pk=target.pk).filter(invoice_number=value)
    taken = _invalid("Another invoice already has this number.")
    if shop.exists() or registration.exists():
        raise taken
    setattr(target, field, value)
    manual = "number_set_manually" if isinstance(target, Invoice) else "invoice_number_set_manually"
    setattr(target, manual, True)
    try:
        with transaction.atomic():
            target.save(update_fields=[field, manual] if isinstance(target, Invoice) else [field, manual, "modified"])
    except IntegrityError:
        raise taken from None
    audit.record(actor, "invoice.number_changed", target=target, changes={field: {"from": old, "to": value}}, target_label=value)
    return True


def change_invoice_number(actor, invoice: Invoice, number: str) -> None:
    with transaction.atomic():
        locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
        changed = _change(actor, locked, "number", number)
    if changed:
        invoices.invalidate_cache(locked.order)  # after the commit, so the PDF is not rebuilt with the old number


def change_registration_invoice_number(actor, batch: RegistrationBatch, number: str) -> None:
    with transaction.atomic():
        locked = RegistrationBatch.objects.select_for_update().get(pk=batch.pk)
        if not locked.invoice_number:
            raise Conflict("The invoice is not confirmed yet.", code="not_confirmed")
        invoicing.keep_sequence(locked.invoice_number)
        _change(actor, locked, "invoice_number", number)


def _check_release(held: bool, manual: bool, confirm_automatic: bool) -> None:
    if not held:
        raise Conflict("This invoice was already sent.", code="already_sent")
    if externally_managed() and not manual and not confirm_automatic:
        raise Conflict("This invoice still has its automatic number.", code="automatic_number")


def _due_from_today(due: datetime.date | None, issued: datetime.datetime) -> datetime.date | None:
    """The payment term starts when the invoice is sent: the due date moves on by the time the invoice was held."""
    if due is None:
        return None
    return due + max(timezone.localdate() - timezone.localdate(issued), datetime.timedelta())


def release_invoice(actor, invoice: Invoice, *, confirm_automatic: bool = False) -> None:
    """Send a held shop or charge invoice: the member can see it from now on and is told, with the PDF."""
    with transaction.atomic():
        locked = Invoice.objects.select_for_update().select_related("order").get(pk=invoice.pk)
        order = locked.order
        if order.fulfillment_status == Order.FulfillmentStatus.CANCELLED:
            raise Conflict("This order is cancelled.", code="order_cancelled")
        _check_release(locked.held, locked.number_set_manually, confirm_automatic)
        old_due, locked.due_date = locked.due_date, _due_from_today(locked.due_date, locked.issued_at)
        locked.held = False
        locked.save(update_fields=["held", "due_date"])
        audit.record(actor, "invoice.sent", target=locked, changes={"due_date": {"from": old_due, "to": locked.due_date}}, target_label=locked.number)
        kind = "charge" if order.kind == Order.Kind.CHARGE else "invoice"
        transaction.on_commit(lambda: shop_notifications.dispatch(kind, order.pk))
    invoices.invalidate_cache(order)  # the PDF shows the due date


def release_registration_invoice(actor, batch: RegistrationBatch, *, confirm_automatic: bool = False) -> None:
    """Send a held registration invoice to the contact."""
    with transaction.atomic():
        locked = RegistrationBatch.objects.select_for_update().get(pk=batch.pk)
        if locked.cancelled_at:
            raise Conflict("This registration is cancelled.", code="cancelled")
        _check_release(locked.invoice_held, locked.invoice_number_set_manually, confirm_automatic)
        # instalments are counted from the due date, so they move along
        old_due, locked.invoice_due_date = locked.invoice_due_date, _due_from_today(locked.invoice_due_date, locked.confirmed_at)
        locked.invoice_held = False
        locked.save(update_fields=["invoice_held", "invoice_due_date", "modified"])
        audit.record(actor, "invoice.sent", target=locked, changes={"invoice_due_date": {"from": old_due, "to": locked.invoice_due_date}}, target_label=locked.invoice_number)
        transaction.on_commit(lambda: notifications.send_invoice(locked.pk))
