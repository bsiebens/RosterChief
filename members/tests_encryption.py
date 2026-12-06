from cryptography.fernet import Fernet
from django.core.management import call_command
from django.db import connection
from django_tenants.utils import schema_context
from django.test import override_settings
from phonenumber_field.phonenumber import PhoneNumber

from members.models import Member
from rosterchief import encryption
from members.tests_services import ServiceTestBase


class EncryptedPhoneTests(ServiceTestBase):
    def setUp(self):
        super().setUp()
        ctx = schema_context(self.club.schema_name)
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def raw_phone(self, member):
        with connection.cursor() as cursor:
            cursor.execute("SELECT phone, emergency_phone FROM members_member WHERE id = %s", [member.pk])
            return cursor.fetchone()

    def test_stored_as_ciphertext_and_read_back_as_a_phone_number(self):
        member = Member.objects.create(first_name="A", last_name="B", phone="+32470123456", emergency_phone="+31612345678")
        raw_phone, raw_emergency = self.raw_phone(member)
        self.assertTrue(raw_phone.startswith("enc1:") and "470123456" not in raw_phone)
        self.assertTrue(raw_emergency.startswith("enc1:"))
        member = Member.objects.get(pk=member.pk)
        self.assertIsInstance(member.phone, PhoneNumber)
        self.assertEqual(member.phone.as_e164, "+32470123456")
        self.assertEqual(member.emergency_phone.as_e164, "+31612345678")

    def test_empty_stays_null(self):
        member = Member.objects.create(first_name="A", last_name="B")
        self.assertEqual(self.raw_phone(member), (None, None))
        self.assertIsNone(Member.objects.get(pk=member.pk).phone)

    def test_legacy_plaintext_reads_and_is_encrypted_on_next_write(self):
        member = Member.objects.create(first_name="A", last_name="B")
        with connection.cursor() as cursor:
            cursor.execute("UPDATE members_member SET phone = '+32470123456' WHERE id = %s", [member.pk])
        member = Member.objects.get(pk=member.pk)
        self.assertEqual(member.phone.as_e164, "+32470123456")
        member.save()
        self.assertTrue(self.raw_phone(member)[0].startswith("enc1:"))

    def test_key_rotation(self):
        old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        try:
            with override_settings(FIELD_ENCRYPTION_KEYS=[old]):
                encryption.reset_keys()
                member = Member.objects.create(first_name="A", last_name="B", phone="+32470123456")
            with override_settings(FIELD_ENCRYPTION_KEYS=[new, old]):
                encryption.reset_keys()
                self.assertEqual(Member.objects.get(pk=member.pk).phone.as_e164, "+32470123456")
                call_command("rotate_field_encryption", stdout=open("/dev/null", "w"))
            with override_settings(FIELD_ENCRYPTION_KEYS=[new]):
                encryption.reset_keys()
                self.assertEqual(Member.objects.get(pk=member.pk).phone.as_e164, "+32470123456")
        finally:
            encryption.reset_keys()
