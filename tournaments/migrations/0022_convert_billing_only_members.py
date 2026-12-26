"""People outside the club (guest team contacts, sponsors, web store guests) used to get a login-less ``Member`` record only so an order could be
billed to them. Their name and email now live on the order (``Order.payer_name`` / ``payer_email``), so those records are removed.

Deleting a person can not be undone, so a record is only touched when billing is demonstrably all it was ever used for (``_qualifies``). Runs
before the ``payer`` fields of ``TournamentTeam`` and ``SponsorAgreement`` are removed, and after the latest migration of every app that points at
``Member``, so that all those relations are part of the state it inspects."""

import logging

from django.db import migrations
from django.db.models import Q

from rosterchief.encryption import EncryptedPhoneNumberField

log = logging.getLogger(__name__)

#: The foreign keys that only say who is invoiced.
PAYER_FIELDS = {("tournaments.tournamentteam", "payer"), ("sponsoring.sponsoragreement", "payer")}
#: What the billing code filled in (and the bookkeeping columns); every other column must still have its default.
FILLED_BY_BILLING = {"id", "created", "modified", "first_name", "last_name", "email"}


def _billing_orders() -> Q:
    """Orders that could be made for someone outside the club: charges and public web store orders."""
    return Q(kind="charge") | (Q(public_token__isnull=False) & ~Q(public_token=""))


def _has_only_default_data(Member, member_pk, db) -> bool:
    fields = [f for f in Member._meta.concrete_fields if f.name not in FILLED_BY_BILLING]
    # Encrypted columns are checked in SQL, so that nothing has to be decrypted.
    empty = Member.objects.using(db).filter(pk=member_pk)
    for field in fields:
        if isinstance(field, EncryptedPhoneNumberField):
            empty = empty.filter(Q(**{f"{field.name}__isnull": True}) | Q(**{field.name: ""}))
    values = empty.values(*[f.attname for f in fields if not isinstance(f, EncryptedPhoneNumberField)]).first()
    if values is None:
        return False
    return all(values[f.attname] in (None, "") or values[f.attname] == f.get_default() for f in fields if f.attname in values)


def _used_elsewhere(Member, member_pk, db) -> bool:
    """Whether anything but billing points at this person. Includes the reverse side of many-to-many fields and of ``related_name="+"`` keys."""
    for relation in Member._meta.get_fields(include_hidden=True):
        if not (relation.is_relation and relation.auto_created and not relation.concrete):
            continue
        model, name = relation.related_model, relation.field.name
        if (model._meta.label_lower, name) in PAYER_FIELDS:
            continue
        rows = model._base_manager.using(db).filter(**{name: member_pk})
        if model._meta.label_lower == "shop.order" and name == "purchaser":
            rows = rows.exclude(_billing_orders())
        if rows.exists():
            return True
    # Many-to-many fields declared on Member itself.
    return any(getattr(Member._base_manager.using(db).only("pk").get(pk=member_pk), field.name).exists() for field in Member._meta.many_to_many)


def _billed_member_ids(apps, db) -> set:
    Order = apps.get_model("shop", "Order")
    ids = set(Order.objects.using(db).filter(_billing_orders(), purchaser__isnull=False).values_list("purchaser_id", flat=True))
    for label, name in PAYER_FIELDS:
        model = apps.get_model(label)
        ids.update(model.objects.using(db).filter(**{f"{name}__isnull": False}).values_list(f"{name}_id", flat=True))
    return ids


def _qualifies(Member, member, db) -> bool:
    if member["user_id"] is not None or not f"{member['first_name']} {member['last_name']}".strip():
        return False
    return _has_only_default_data(Member, member["pk"], db) and not _used_elsewhere(Member, member["pk"], db)


def convert_billing_only_members(apps, schema_editor):
    Member = apps.get_model("members", "Member")
    Order = apps.get_model("shop", "Order")
    db = schema_editor.connection.alias
    converted = 0
    for member in Member.objects.using(db).filter(pk__in=_billed_member_ids(apps, db)).values("pk", "user_id", "first_name", "last_name", "email"):
        if not _qualifies(Member, member, db):
            continue
        name = f"{member['first_name']} {member['last_name']}".strip()
        # One update: the check constraint wants the member gone and the name present at the same time. Invoices keep their own snapshot.
        Order.objects.using(db).filter(purchaser_id=member["pk"]).update(purchaser=None, payer_name=name[:255], payer_email=member["email"])
        Member.objects.using(db).filter(pk=member["pk"]).delete()
        converted += 1
    log.info("Converted %s billing-only member record(s) to outside payers in schema %s.", converted, getattr(schema_editor.connection, "schema_name", db))


class Migration(migrations.Migration):
    dependencies = [
        ("chat", "0003_audiencerule_group"),
        ("evaluations", "0003_evaluation_release"),
        ("events", "0020_game_player_matches"),
        ("formbuilder", "0004_field_visible_to_family"),
        ("members", "0023_member_calendar_from_gathering"),
        ("news", "0002_review_note"),
        ("registration", "0008_invoice_hold"),
        ("shop", "0018_outside_payer"),
        ("sponsoring", "0005_sponsor_notices"),
        ("teams", "0005_lineupslotposition"),
        ("tournaments", "0021_flat_referee_fee"),
    ]

    operations = [
        # One way: the removed records can not be brought back.
        migrations.RunPython(convert_billing_only_members, migrations.RunPython.noop),
    ]
