"""Deleting a (draft) tournament. A draft can already hold applications and teams, so whoever that affects is warned by mail."""

from dataclasses import dataclass

from django.db import transaction

from ..models import TournamentRegistration
from . import billing, notifications


@dataclass(frozen=True)
class Affected:
    name: str
    contact_name: str
    email: str  # empty: nobody to mail (a club team, or no address on file)
    invoiced: bool


def affected_teams(tournament) -> list[Affected]:
    """The teams taking part (not withdrawn) and the applications still waiting. Rejected and withdrawn ones are out already."""
    found = []
    teams = tournament.teams.select_related("team", "registration", "deposit_order", "balance_order")
    for team in teams.filter(withdrawn_at__isnull=True):
        source = team if team.foreign_contact_email else team.registration
        outside = team.team_id is None and source is not None
        found.append(Affected(team.display_name, source.foreign_contact_name if outside else "", source.foreign_contact_email if outside else "", billing.managed(team)))
    for registration in tournament.registrations.select_related("team").filter(status=TournamentRegistration.Status.PENDING):
        outside = registration.team_id is None
        found.append(Affected(registration.display_name, registration.foreign_contact_name if outside else "", registration.foreign_contact_email if outside else "", False))
    return sorted(found, key=lambda a: a.name.casefold())


def delete_tournament(tournament) -> dict:
    """Delete ``tournament`` and the calendar event it created, then mail every affected team that has an address. Returns the names of
    the teams ``notified`` and of those ``not_notified`` (no address, or the mail did not leave), for the organisers to tell themselves."""
    teams = affected_teams(tournament)
    name, dates, contact = tournament.name, tournament.date_range(), tournament.contact_email
    days = f"{dates[0]:%d/%m/%Y}" + (f" - {dates[-1]:%d/%m/%Y}" if len(dates) > 1 else "") if dates else ""
    with transaction.atomic():
        event = tournament.event  # always the one ensure_home_team created: the API never links an event by hand
        tournament.delete()
        if event is not None:
            event.delete()
    result = {"notified": [], "not_notified": []}
    for team in teams:
        sent = bool(team.email) and notifications.send_tournament_removed_email(team, tournament_name=name, days=days, contact_email=contact)
        result["notified" if sent else "not_notified"].append(team.name)
    return result
