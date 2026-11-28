"""Photo consent of a club's people (``Member.photo_public_consent``), switched on for everyone at once from the platform.

Consent is a yes/no field, so "no" alone does not say whether somebody refused or was never asked. People whose records
show they said no are therefore left alone (``WITHDREW`` / ``REGISTERED_WITHOUT``). A refusal that was never recorded here
(on paper, by email, lost in an import) cannot be seen: the club has to know it has permission."""

from django.db import transaction
from django.utils import timezone
from django_tenants.utils import schema_context

from members.models import AuditEntry, Member
from members.services import audit as member_audit
from registration.models import RegistrationDetails

#: Their history shows consent being switched off again, by themselves, a guardian or an administrator.
WITHDREW = "withdrew"
#: They came through the registration form, which asks for consent, and still have none.
REGISTERED_WITHOUT = "registered_without"


def _split() -> tuple[list[Member], list[tuple[Member, str]]]:
    """The people without consent: ``(to enable, [(skipped, reason), ...])``."""
    without = list(Member.objects.select_for_update().filter(photo_public_consent=False).order_by("last_name", "first_name"))
    ids = [m.pk for m in without]
    withdrew = set(AuditEntry.objects.filter(member_id__in=ids, action="member.updated", changes__photo_public_consent__from=True, changes__photo_public_consent__to=False).values_list("member_id", flat=True))
    registered = set(RegistrationDetails.objects.filter(member_id__in=ids).values_list("member_id", flat=True))
    pending, skipped = [], []
    for member in without:
        if member.pk in withdrew:
            skipped.append((member, WITHDREW))
        elif member.pk in registered:
            skipped.append((member, REGISTERED_WITHOUT))
        else:
            pending.append(member)
    return pending, skipped


def _overview(pending, skipped) -> dict:
    return {
        "members": Member.objects.count(),
        "consented": Member.objects.filter(photo_public_consent=True).count(),
        "to_enable": len(pending),
        "skipped": [{"id": m.pk, "name": m.get_full_name(), "reason": reason} for m, reason in skipped],
    }


def photo_consent(club) -> dict:
    with schema_context(club.schema_name), transaction.atomic():
        return _overview(*_split())


def enable_for_everyone(actor, club) -> dict:
    """Tick consent for every person of the club who has none and never said no (see the module docstring). A one-off: people
    added later start without it, and anyone can be unticked again. Each change lands in that person's history. Returns the
    overview as it is afterwards, plus ``updated``."""
    with schema_context(club.schema_name), transaction.atomic():
        pending, skipped = _split()
        Member.objects.filter(pk__in=[m.pk for m in pending]).update(photo_public_consent=True, modified=timezone.now())
        for member in pending:
            member_audit.record(actor, "member.updated", member=member, target=member, changes={"photo_public_consent": {"from": False, "to": True}})
        return {**_overview([], skipped), "updated": len(pending)}
