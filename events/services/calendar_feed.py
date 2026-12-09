"""The personal calendar link: one secret iCalendar feed per account (``CalendarFeed``), served without login at
``GET /api/v1/public/calendar/<token>.ics``. It holds the events of the signed-in person and of the children they manage (the same people
the member app shows), as player and as staff, plus those of co-parents who share their calendar. The token is the opt-in: switching the link off removes it, replacing it makes the old link stop working at once.
Every change is audited."""

import datetime
import secrets

from django.db import transaction
from django.utils import timezone

from events.models import ASSUMED_EVENT_DURATION, CalendarFeed
from events.services.calendar import StaffRow, calendar_rows, shared_with
from members.models import Member
from members.services import audit

BACK = datetime.timedelta(days=30)
AHEAD = datetime.timedelta(days=365)
ALARM = datetime.timedelta(minutes=60)
PRODID = "-//RosterChief//Calendar feed//EN"


def get(user) -> CalendarFeed | None:
    return CalendarFeed.objects.filter(user=user).first()


@transaction.atomic
def enable(actor, member: Member, *, rotate: bool = False) -> CalendarFeed:
    """The account's feed: created when missing, its token replaced with ``rotate``."""
    feed = get(actor)
    if feed is not None and not rotate:
        return feed
    token = secrets.token_urlsafe(24)
    if feed is None:
        feed = CalendarFeed.objects.create(user=actor, token=token)
        audit.record(actor, "calendar_feed.enabled", member=member, target=feed)
    else:
        feed.token = token
        feed.save(update_fields=["token", "modified"])
        audit.record(actor, "calendar_feed.rotated", member=member, target=feed)
    return feed


@transaction.atomic
def disable(actor, member: Member) -> None:
    feed = get(actor)
    if feed is not None:
        label = str(feed)
        feed.delete()
        audit.record(actor, "calendar_feed.disabled", member=member, target_label=label)


def feed_for_token(token: str) -> CalendarFeed | None:
    return CalendarFeed.objects.select_related("user").filter(token=token).first() if token else None


# -- the iCalendar document --


def _escape(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Lines are at most 75 octets; longer ones continue on the next line after a space (never inside a UTF-8 character)."""
    data = line.encode()
    if len(data) <= 75:
        return line
    parts, current, size = [], "", 0
    for char in line:
        width = len(char.encode())
        if size + width > (75 if not parts else 74):
            parts.append(current)
            current, size = "", 0
        current += char
        size += width
    parts.append(current)
    return "\r\n ".join(parts)


def _utc(value: datetime.datetime) -> str:
    return value.astimezone(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")


def _location(location) -> str:
    if location is None:
        return ""
    place = ", ".join(part for part in (location.address, " ".join(part for part in (location.zip_code, location.city) if part)) if part)
    return f"{location.name}, {place}" if place else location.name


def _answer(row) -> str:
    return row.role if isinstance(row, StaffRow) else row.get_status_display()


def _description(rows: list, *, host: str, from_gathering: bool = False) -> str:
    """One event, whoever of the family is part of it: the meet-up time, then the answer (or staff role) of each person."""
    event = rows[0].event
    lines = []
    if event.gathering:
        lines.append(f"Gathering: {timezone.localtime(event.gathering):%H:%M}")
        if from_gathering and event.gathering < event.start:
            lines.append(f"Start: {timezone.localtime(event.start):%H:%M}")
    if len(rows) == 1:
        lines.append(f"Role: {rows[0].role}" if isinstance(rows[0], StaffRow) else f"Answer: {rows[0].get_status_display()}")
    else:
        lines += [f"{row.member.first_name}: {_answer(row)}" for row in rows]
    if event.opponent_id:
        lines.append(f"Opponent: {event.opponent.name}")
    if event.cancelled:
        lines.append("This event is cancelled.")
    notes = (getattr(event, "notes", "") or "").strip()
    if notes:
        lines += ["", notes]
    return "\n".join(lines)


def _vevent(rows: list, viewer: Member, host: str, *, alarm: bool = True) -> list[str]:
    """One VEVENT for an event and everyone (``rows``: the viewer, their children, co-parents) who is part of it. The title carries
    names only when the viewer is not part of it themself. With the viewer's ``calendar_from_gathering`` the entry begins at the meet-up time
    (the real start goes in the description); the reminder stays an hour before that."""
    event = rows[0].event
    from_gathering = viewer.calendar_from_gathering and event.gathering is not None and event.gathering < event.start
    begin = event.gathering if from_gathering else event.start
    end = event.end if event.end and event.end > event.start else event.start + ASSUMED_EVENT_DURATION
    title = event.title if any(row.member_id == viewer.pk for row in rows) else f"{event.title} ({', '.join(row.member.first_name for row in rows)})"
    lines = [
        "BEGIN:VEVENT",
        f"UID:{event.pk}@{host}",
        f"DTSTAMP:{_utc(event.modified)}",
        f"LAST-MODIFIED:{_utc(event.modified)}",
        f"DTSTART:{_utc(begin)}",
        f"DTEND:{_utc(end)}",
        f"SUMMARY:{_escape(title)}",
    ]
    if place := _location(event.location):
        lines.append(f"LOCATION:{_escape(place)}")
    lines.append(f"DESCRIPTION:{_escape(_description(rows, host=host, from_gathering=viewer.calendar_from_gathering))}")
    lines.append(f"STATUS:{'CANCELLED' if event.cancelled else 'CONFIRMED'}")
    if alarm and not event.cancelled:
        before = ALARM + (event.start - event.gathering if event.gathering and event.gathering < event.start and not from_gathering else datetime.timedelta())
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape(event.title)}", f"TRIGGER:-PT{int(before.total_seconds() // 60)}M", "END:VALARM"]
    lines.append("END:VEVENT")
    return lines


def build_ics(viewer: Member, people: dict, *, club_name: str, host: str, now: datetime.datetime | None = None) -> str:
    """The calendar of ``viewer`` and the managed children in ``people`` (``{member id: Member}``, viewer included): the events they answer
    and those they are on the staff for. An event several of them are part of is one entry, listing each person's answer. Co-parents who share their calendar are added too; an event only they are part of has no reminder."""
    now = now or timezone.now()
    partners = shared_with(viewer)
    rows = calendar_rows([*people, *partners], (now - BACK, now + AHEAD))
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_escape(club_name)}", "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"]
    by_event: dict = {}
    for row in rows:  # one entry per event, however many of the family are part of it
        by_event.setdefault(row.event.pk, []).append(row)
    for group in by_event.values():
        group.sort(key=lambda row: (row.member_id != viewer.pk, row.member.first_name))  # the viewer first, then the others by name
        lines += _vevent(group, viewer, host, alarm=any(row.member_id not in partners for row in group))
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
