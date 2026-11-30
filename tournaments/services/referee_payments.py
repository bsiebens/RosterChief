"""What the referees of a tournament are paid: one fee per referee for the whole tournament (the tournament's, or a referee's own), and
the form per referee that is printed and signed. Branded like the club's other referee payment forms."""

from decimal import Decimal

from django.utils import translation

from events.services import payment_forms

from . import referees as referees_svc
from .pdf import _write_pdf

LABELS = {
    "en": {
        "title": "Referee payment form", "referee": "Referee", "date": "Date", "time": "Time", "game": "Game", "games": "Games", "fee": "Tournament fee",
        "travel": "Travel and other costs", "total": "Total paid", "none": "No games assigned.", "sign_referee": "Referee signature", "collected": "Picked up by",
        "pays": "{club} pays the amount below to the referee for officiating at {tournament}.", "transfer": "Bank transfer", "account": "account number", "cash": "Cash", "footer": "payment form",
    },
    "nl": {
        "title": "Betaalformulier scheidsrechter", "referee": "Scheidsrechter", "date": "Datum", "time": "Uur", "game": "Wedstrijd", "games": "Wedstrijden", "fee": "Toernooivergoeding",
        "travel": "Verplaatsing en andere kosten", "total": "Totaal betaald", "none": "Geen wedstrijden toegewezen.", "sign_referee": "Handtekening scheidsrechter", "collected": "Opgehaald door",
        "pays": "{club} betaalt onderstaand bedrag aan de scheidsrechter voor het fluiten op {tournament}.", "transfer": "Overschrijving", "account": "rekeningnummer", "cash": "Contant", "footer": "betaalformulier",
    },
    "fr": {
        "title": "Formulaire de paiement de l'arbitre", "referee": "Arbitre", "date": "Date", "time": "Heure", "game": "Match", "games": "Matchs", "fee": "Indemnité du tournoi",
        "travel": "Déplacement et autres frais", "total": "Total payé", "none": "Aucun match attribué.", "sign_referee": "Signature de l'arbitre", "collected": "Perçu par",
        "pays": "{club} verse le montant ci-dessous à l'arbitre pour avoir officié à {tournament}.", "transfer": "Virement", "account": "numéro de compte", "cash": "Espèces", "footer": "formulaire de paiement",
    },
}  # fmt: skip


def fee_of(tournament, referee) -> Decimal:
    return tournament.referee_fee if referee.fee is None else referee.fee


def context(club, tournament, referee=None, lang: str = "en") -> dict:
    """One sheet per referee: everyone in the pool, or just ``referee``. Their games are listed for reference."""
    lang = lang if lang in LABELS else "en"
    plan = referees_svc.plan_of(tournament)
    sheets = []
    for person in plan.people:
        pool = person.referee
        if referee is not None and pool.pk != referee.pk:
            continue
        rows = [{"start": g.start, "game": f"{g.match.home_display} – {g.match.away_display}"} for g in plan.doing[pool.pk]]
        sheets.append({"name": pool.display_name, "rows": rows, "fee": fee_of(tournament, pool)})
    labels = {key: text.format(club=club.name, tournament=tournament.name) for key, text in LABELS[lang].items()}
    return {
        "club": club, "tournament": tournament, "sheets": sheets, "L": labels, "lang": lang, "official_name": club.legal_name or club.name,
        "logo": payment_forms.logo_data_uri(club), "address": payment_forms.document_address(club), **payment_forms.colors(club),
    }  # fmt: skip


def pdf(club, tournament, referee=None, lang: str = "en") -> bytes:
    data = context(club, tournament, referee, lang)
    with translation.override(data["lang"]):  # month names in the form's language
        return _write_pdf("tournaments/pdf/referee_payment.html", data)
