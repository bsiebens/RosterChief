"""What a club calls the documents it sends. With ``Club.official_invoices`` on (the default) they are invoices; a club that issues its
official invoices somewhere else turns it off and everything it sends is a *payment slip* instead. Texts are written with "invoice" and
passed through ``relabel``, so there is one place that knows the other words (the web app has the same list in ``lib/wording.ts``).
The platform's own invoices to a club (``billing``) are not touched."""

import re

# Longest form and set phrases first. Dutch "factuur" and French "facture" keep their gender in the new words, so the sentences around them stay right.
_TERMS = {
    "en": [
        (r"\bto invoice\b", "to bill"),
        (r"\binvoice someone\b", "bill someone"),
        (r"\binvoice days\b", "bill days"),
        (r"\ban invoice\b", "a payment slip"),
        (r"\binvoicing\b", "billing"),
        (r"\binvoiced\b", "billed"),
        (r"\binvoices\b", "payment slips"),
        (r"\binvoice\b", "payment slip"),
    ],
    "nl": [
        (r"te factureren", "aan te rekenen"),
        (r"factureer iemand", "vraag betaling aan iemand"),
        (r"gefactureerd", "aangerekend"),
        (r"factureren", "aanrekenen"),
        (r"facturatie", "betalingen"),
        (r"facturen", "betaalnota’s"),
        (r"factuur", "betaalnota"),
    ],
    "fr": [
        (r"\bne peut pas être facturée\b", "ne peut pas faire l’objet d’une note de paiement"),
        (r"\bpersonnes facturées\b", "personnes qui paient"),
        (r"\bfacturation\b", "gestion des paiements"),
        (r"\bfacturées\b", "demandées"),
        (r"\bfacturée\b", "demandée"),
        (r"\bfacturés\b", "demandés"),
        (r"\bfacturé\b", "demandé"),
        (r"\bfactures\b", "notes de paiement"),
        (r"\bfacture\b", "note de paiement"),
    ],
}  # fmt: skip
_PATTERNS = {lang: [(re.compile(pattern, re.IGNORECASE), word) for pattern, word in terms] for lang, terms in _TERMS.items()}
#: ``{invoice_number}`` and friends are filled in later: they are names, not words.
_PLACEHOLDER = re.compile(r"(\{[^{}]*\})")


def uses_payment_slips(club=None) -> bool:
    if club is None:
        from events.services.attendance import current_club

        club = current_club()
    return club is not None and not getattr(club, "official_invoices", True)


def _matching_case(found: str, word: str) -> str:
    return word[0].upper() + word[1:] if found[0].isupper() else word


def relabel(text: str, lang: str = "en", club=None) -> str:
    """``text`` in the words of ``club`` (default: the current one); unchanged for a club that issues official invoices."""
    if not text or not uses_payment_slips(club):
        return text
    parts = _PLACEHOLDER.split(str(text))
    for i in range(0, len(parts), 2):
        for pattern, word in _PATTERNS.get((lang or "en").split("-")[0].lower(), _PATTERNS["en"]):
            parts[i] = pattern.sub(lambda m, word=word: _matching_case(m.group(), word), parts[i])
    return "".join(parts)
