"""Who an order is billed to. A member of the club is linked; anyone else (a guest team's contact, a sponsor, a web store guest, someone
invoiced once) gets no member record, their name and email are stored on the order (``Order.payer_name`` / ``payer_email``)."""

from dataclasses import dataclass

from members.models import Member


@dataclass(frozen=True)
class Payer:
    """Either ``member``, or ``name`` (and usually ``email``) of someone outside the club."""

    member: Member | None = None
    name: str = ""
    email: str = ""

    def order_fields(self) -> dict:
        """The ``Order`` fields that say who it is for; always all three, so assigning them replaces an earlier payer completely."""
        return {"purchaser": self.member, "payer_name": "" if self.member else self.name, "payer_email": "" if self.member else self.email}


def resolve_payer(name: str, email: str = "", *, fallback_name: str = "") -> Payer:
    """The member with this email address (any case) when there is one, else an outside payer."""
    email = (email or "").strip()
    member = Member.objects.filter(email__iexact=email).first() if email else None
    if member is not None:
        return Payer(member=member)
    return Payer(name=((name or "").strip() or (fallback_name or "").strip() or email or "?")[:255], email=email)
