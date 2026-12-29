"""Scorekeeper links: one per field, opened with a PIN, usable only on the tournament's own days. The right PIN gives the browser a signed
access token carrying the name the person typed; it is sent along with every call."""

import secrets

from django.core import signing
from django.utils import timezone

from ..models import Tournament, TournamentScorekeeper

SALT = "tournament-scorekeeper"
MAX_AGE = 14 * 24 * 3600


def is_open(tournament: Tournament) -> bool:
    return tournament.status != Tournament.Status.CANCELLED and tournament.start_date <= timezone.localdate() <= tournament.end_date


def pin_ok(link: TournamentScorekeeper, pin: str) -> bool:
    return secrets.compare_digest(link.pin.encode(), pin.strip().encode())


def make_access(link: TournamentScorekeeper, name: str) -> str:
    return signing.dumps({"s": str(link.pk), "n": name}, salt=SALT)


def scorekeeper_name(link: TournamentScorekeeper, access: str | None) -> str | None:
    """The name of the person behind a valid access token of this link, else None."""
    try:
        data = signing.loads(access or "", salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature:
        return None
    return data.get("n") if data.get("s") == str(link.pk) else None
