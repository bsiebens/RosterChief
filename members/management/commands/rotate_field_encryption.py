from django.core.management.base import BaseCommand
from django_tenants.utils import get_tenant_model, schema_context

from members.models import Member


class Command(BaseCommand):
    help = "Re-encrypts every encrypted member column with the first key in DJANGO_FIELD_ENCRYPTION_KEYS (run after putting a new key in front, before dropping the old one)."

    def handle(self, *args, **options):
        total = 0
        for club in get_tenant_model().objects.exclude(schema_name="public"):
            with schema_context(club.schema_name):
                for member in Member.objects.exclude(phone=None, emergency_phone=None).iterator():
                    Member.objects.filter(pk=member.pk).update(phone=member.phone, emergency_phone=member.emergency_phone)
                    total += 1
        self.stdout.write(f"Re-encrypted {total} member rows.")
