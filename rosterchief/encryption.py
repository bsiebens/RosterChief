"""Application-level encryption of personal data columns (on top of the encrypted disk).

``EncryptedPhoneNumberField`` stores a phone number as a Fernet token (AES-128-CBC + HMAC-SHA256) behind an ``enc1:`` marker.
The key is not in the database: it comes from ``FIELD_ENCRYPTION_KEYS`` (the ``DJANGO_FIELD_ENCRYPTION_KEYS`` setting), so a
database dump, a backup or a replica alone does not reveal the numbers.

- Several keys are allowed, comma-separated. The first one encrypts, all of them decrypt, so a key is rotated by putting a
  new one in front, running ``manage.py rotate_field_encryption`` and only then dropping the old one.
- A value without the marker is read as plaintext (a row written before the column was encrypted); the next save encrypts it.
- The column cannot be filtered, ordered or searched in SQL (every encryption of the same number differs). Only use this for
  data that is read back and shown, never for data a query has to match.
- Losing every key loses the data. The key lives in ``app.env`` on the host and must be kept with the age private key.
"""

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from phonenumber_field.modelfields import PhoneNumberField

PREFIX = "enc1:"


@lru_cache(maxsize=1)
def _fernet() -> MultiFernet:
    keys = list(getattr(settings, "FIELD_ENCRYPTION_KEYS", None) or [])
    if not keys:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEYS is empty: set DJANGO_FIELD_ENCRYPTION_KEYS (a Fernet key, see rosterchief/encryption.py).")
    try:
        return MultiFernet([Fernet(key) for key in keys])
    except ValueError as exc:
        raise ImproperlyConfigured("DJANGO_FIELD_ENCRYPTION_KEYS holds a key that is not a valid Fernet key (32 url-safe base64 bytes).") from exc


def reset_keys() -> None:
    """Forget the loaded keys (tests that change ``FIELD_ENCRYPTION_KEYS``)."""
    _fernet.cache_clear()


def encrypt_text(plain: str) -> str:
    return PREFIX + _fernet().encrypt(plain.encode()).decode()


def decrypt_text(stored: str) -> str:
    """The plaintext of a stored value; a value without the marker is legacy plaintext and comes back unchanged."""
    if not stored.startswith(PREFIX):
        return stored
    try:
        return _fernet().decrypt(stored[len(PREFIX) :].encode()).decode()
    except InvalidToken as exc:
        raise ImproperlyConfigured("A stored value cannot be decrypted with DJANGO_FIELD_ENCRYPTION_KEYS: wrong or missing key.") from exc


def is_encrypted(stored: str) -> bool:
    return stored.startswith(PREFIX)


class EncryptedPhoneNumberField(PhoneNumberField):
    """A ``PhoneNumberField`` whose column holds ciphertext. Python code sees ordinary ``PhoneNumber`` values."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", 512)  # a token is ~100-150 characters, the plain column was 128
        super().__init__(*args, **kwargs)

    def get_prep_value(self, value):
        plain = super().get_prep_value(value)
        return encrypt_text(plain) if plain else plain

    def from_db_value(self, value, expression, connection):
        return super().from_db_value(decrypt_text(value) if value else value, expression, connection)
