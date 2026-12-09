"""Read helpers for the calendar API. Everyone in the management app may view every event; whether the viewer may
edit one is computed by the API with ``members.services.access.can_manage_event``.

Series are not expanded here: their occurrences are real Event rows, generated up to a rolling horizon
(events.services.recurrence.HORIZON_DAYS ahead), so a range further out than that shows no occurrences of an
open-ended series yet. Cancelled events are included (``event.cancelled`` flags them) so the calendar can strike them
through.
"""

import datetime
from dataclasses import dataclass

from django.db.models import Exists, OuterRef, Prefetch, Q

from events.models import Attendance, Event
from events.services.attendance import _season_resolver
from members.models import FamilyMembership, GroupMembership, Member
from teams.models import StaffAssignment, TeamMembership


def events_between(
    start: datetime.datetime,
    end: datetime.datetime,
    *,
    team_id=None,
    group_id=None,
    location_id=None,
    opponent_id=None,
    kind: str | None = None,
    mine_member: Member | None = None,
):
    """Events overlapping ``[start, end)`` (an event without an end counts as an instant at its start), ordered by
    start, with location / opponent / series / season joined and teams / groups prefetched (no N+1 for a list).

    Filters: ``team_id`` / ``group_id`` (the event lists that team / group), ``location_id``, ``opponent_id``,
    ``kind`` (an Event.EventKind value), ``mine_member``: events whose audience includes that member (on the roster or
    staff of one of its teams in the event's season, in one of its groups, invited, or club-wide; never when
    explicitly excluded).
    """
    qs = Event.objects.filter(start__lt=end).filter(Q(end__gt=start) | Q(end__isnull=True, start__gte=start))
    if team_id:
        qs = qs.filter(teams__pk=team_id)
    if group_id:
        qs = qs.filter(groups__pk=group_id)
    if location_id:
        qs = qs.filter(location_id=location_id)
    if opponent_id:
        qs = qs.filter(opponent_id=opponent_id)
    if kind:
        qs = qs.filter(kind=kind)
    if mine_member is not None:
        qs = qs.filter(audience_q(mine_member))
    return qs.select_related("location", "opponent", "subtype", "series", "season").prefetch_related(Prefetch("teams"), Prefetch("groups")).order_by("start", "title").distinct()


def audience_q(member) -> Q:
    """Q for the events whose audience includes ``member`` (see events_between)."""
    member_id = getattr(member, "pk", member)
    on_roster = TeamMembership.objects.filter(member_id=member_id, team__scheduled_events=OuterRef("pk"), season=OuterRef("season"))
    on_staff = StaffAssignment.objects.filter(member_id=member_id, team__scheduled_events=OuterRef("pk"), season=OuterRef("season"))
    in_group = GroupMembership.objects.filter(member_id=member_id, group__scheduled_events=OuterRef("pk"))
    invited = Event.invited_members.through.objects.filter(event_id=OuterRef("pk"), member_id=member_id)
    excluded = Event.excluded_members.through.objects.filter(event_id=OuterRef("pk"), member_id=member_id)
    return (Q(club_wide=True) | Exists(on_roster) | Exists(on_staff) | Exists(in_group) | Exists(invited)) & ~Exists(excluded)


@dataclass
class StaffRow:
    """An event someone is on the staff for (coach, manager, ...) without being asked to answer it."""

    event: Event
    member: Member
    role: str

    @property
    def member_id(self):
        return self.member.pk


def staff_rows(member_ids, events) -> list[StaffRow]:
    """One row per event in ``events`` (a queryset) and person of ``member_ids`` who is on the staff of one of its teams in the event's season.

    Staff get no attendance row, so the member app and the calendar feed add these to the answers. Left out: people who have an
    attendance row for the event (they also play, or were invited) and people the event excludes. A fixed number of queries."""
    assignments = list(StaffAssignment.objects.filter(member_id__in=list(member_ids)).select_related("member", "position").order_by("position__ordering", "position__name"))
    if not assignments:
        return []
    events = list(events.filter(teams__in={a.team_id for a in assignments}).select_related("location", "opponent").prefetch_related("teams", "excluded_members").distinct())
    answered = set(Attendance.objects.filter(event__in=events, member_id__in=list(member_ids)).values_list("event_id", "member_id"))
    season_of = _season_resolver()
    rows = []
    for event in events:
        season_id = season_of(event)
        team_ids = {team.pk for team in event.teams.all()}
        skip = {member.pk for member in event.excluded_members.all()} | {member_id for event_id, member_id in answered if event_id == event.pk}
        for a in assignments:
            if a.season_id == season_id and a.team_id in team_ids and a.member_id not in skip:
                rows.append(StaffRow(event, a.member, a.position.name))
                skip.add(a.member_id)
    return rows


def co_parents(member: Member):
    """The other parents / guardians of the families ``member`` is a parent / guardian in (queryset)."""
    families = FamilyMembership.objects.filter(member=member, role__in=FamilyMembership.GUARDIAN_ROLES).values("family_id")
    others = FamilyMembership.objects.filter(family_id__in=families, role__in=FamilyMembership.GUARDIAN_ROLES).values("member_id")
    return Member.objects.filter(pk__in=others).exclude(pk=member.pk).order_by("first_name", "last_name")


def shared_with(viewer: Member) -> dict:
    """``{member id: Member}``: the co-parents who chose to show their events to ``viewer``. For calendars only: it gives no
    right to answer for them or to see anything else of theirs, so they are never part of the people ``viewer`` manages."""
    return {member.pk: member for member in co_parents(viewer).filter(share_calendar=True)}


def calendar_rows(people, window) -> list:
    """Attendance rows and staff rows of ``people`` (member ids) for the events starting inside ``window``, by start."""
    answers = Attendance.objects.filter(member_id__in=list(people), event__start__range=window).select_related("event__location", "event__opponent", "member")
    return sorted([*answers, *staff_rows(people, Event.objects.filter(start__range=window))], key=lambda row: (row.event.start, str(row.member_id), str(row.event.pk)))
