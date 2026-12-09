"""The personal calendar feed: switching it on/off/replacing it, and the public .ics (content, scope, 404s)."""

import datetime

from django.db import connection
from django.test import Client, TestCase
from django.utils import timezone
from django_tenants.utils import schema_context

from club.models import Club, Domain
from club.services import create_club, ensure_member_for_user
from controlpanel.tests import PASSWORD, make_user
from events.models import Attendance, Event, Location, Season
from events.services.calendar_feed import _fold
from members.models import AuditEntry, Family, FamilyMembership, Member
from teams.models import Position, StaffAssignment, Team

Role = FamilyMembership.FamilyRole


class CalendarFeedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        owner = make_user("owner@feed.test")
        platform = Club(schema_name="public", name="Platform", owner=owner)
        platform.auto_create_schema = False
        platform.save()
        Domain.objects.create(domain="testserver", tenant=platform, is_primary=True)
        cls.club = create_club("Feed FC", owner)
        cls.host = Domain.objects.get(tenant=cls.club, is_primary=True).domain
        cls.parent = make_user("parent@feed.test")
        cls.club.add_user(cls.parent)
        cls.viewer = ensure_member_for_user(cls.club, cls.parent)
        cls.stranger = make_user("stranger@feed.test")
        cls.club.add_user(cls.stranger)
        cls.stranger_member = ensure_member_for_user(cls.club, cls.stranger)
        with schema_context(cls.club.schema_name):
            cls.child = Member.objects.create(first_name="Kiddo", last_name="Player")
            cls.other = Member.objects.create(first_name="Someone", last_name="Else")
            family = Family.objects.create(name="Family")
            FamilyMembership.objects.create(family=family, member=cls.viewer, role=Role.PARENT)
            FamilyMembership.objects.create(family=family, member=cls.child, role=Role.CHILD)
            place = Location.objects.create(name="Sporthal", address="Straat 1", city="Gent", zip_code="9000", country="BE")
            now = timezone.now()
            own = Event.objects.create(title="Own, training; evening", kind="training", start=now + datetime.timedelta(days=2), gathering=now + datetime.timedelta(days=2) - datetime.timedelta(minutes=30),
                location=place, notes="Bring water\nand a towel")
            kid = Event.objects.create(title="Kid game", kind="game", start=now + datetime.timedelta(days=3))
            gone = Event.objects.create(title="Cancelled one", kind="training", start=now + datetime.timedelta(days=4), end=now + datetime.timedelta(days=4, hours=1), cancelled=True)
            hidden = Event.objects.create(title="Not for this family", kind="training", start=now + datetime.timedelta(days=5))
            old = Event.objects.create(title="Long ago", kind="training", start=now - datetime.timedelta(days=90))
            for event, member in ((own, cls.viewer), (kid, cls.child), (gone, cls.child), (hidden, cls.other), (old, cls.viewer)):
                Attendance.objects.update_or_create(event=event, member=member, defaults={"status": "present" if event is own else "no_response"})
            cls.kid_event = kid

    def tearDown(self):
        connection.set_schema_to_public()

    def token(self, user):
        login = Client().post("/_allauth/app/v1/auth/login", data={"email": user.email, "password": PASSWORD}, content_type="application/json", HTTP_HOST=self.host)
        return login.json()["meta"]["session_token"]

    def call(self, method, path, user):
        return getattr(Client(), method)(f"/api/v1{path}", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=self.token(user))

    def feed(self, token, host=None):
        return Client().get(f"/api/v1/public/calendar/{token}.ics", HTTP_HOST=host or self.host)

    def test_switch_on_replace_and_off(self):
        self.assertEqual(self.call("get", "/portal/me/calendar-feed", self.parent).json(), {"enabled": False, "url_token": None})
        first = self.call("put", "/portal/me/calendar-feed", self.parent).json()
        self.assertTrue(first["enabled"])
        self.assertEqual(self.call("put", "/portal/me/calendar-feed", self.parent).json()["url_token"], first["url_token"])  # no change without rotate
        second = self.call("put", "/portal/me/calendar-feed?rotate=true", self.parent).json()
        self.assertNotEqual(first["url_token"], second["url_token"])
        self.assertEqual(self.feed(first["url_token"]).status_code, 404)
        self.assertEqual(self.feed(second["url_token"]).status_code, 200)
        self.assertEqual(self.call("delete", "/portal/me/calendar-feed", self.parent).json(), {"enabled": False, "url_token": None})
        self.assertEqual(self.feed(second["url_token"]).status_code, 404)
        with schema_context(self.club.schema_name):
            self.assertEqual(list(AuditEntry.objects.filter(action__startswith="calendar_feed.").order_by("created").values_list("action", flat=True)), ["calendar_feed.enabled", "calendar_feed.rotated", "calendar_feed.disabled"])

    def test_unknown_token_and_platform_host_are_404(self):
        self.assertEqual(self.feed("nope").status_code, 404)
        token = self.call("put", "/portal/me/calendar-feed", self.parent).json()["url_token"]
        self.assertEqual(self.feed(token, host="testserver").status_code, 404)
        self.assertEqual(Client().put("/api/v1/portal/me/calendar-feed", HTTP_HOST=self.host).status_code, 401)

    def test_coached_team_events_are_added_to_the_feed_and_home(self):
        with schema_context(self.club.schema_name):
            today = timezone.localdate()
            season = Season.get_current() or Season.objects.create(start_date=today - datetime.timedelta(days=100), end_date=today + datetime.timedelta(days=100))
            team = Team.objects.create(name="U12")
            position = Position.objects.create(name="Head coach", staff_position=True)
            StaffAssignment.objects.create(team=team, member=self.viewer, season=season, position=position)
            coached = Event.objects.create(title="Coached practice", kind="training", start=timezone.now() + datetime.timedelta(days=6), season=season)
            coached.teams.add(team)
        token = self.call("put", "/portal/me/calendar-feed", self.parent).json()["url_token"]
        text = self.feed(token).content.decode().replace("\r\n ", "")
        self.assertEqual(text.count("BEGIN:VEVENT"), 4)  # the three answers plus the coached one
        self.assertIn("SUMMARY:Coached practice\r\n", text)
        self.assertIn("Role: Head coach", text)
        home = self.call("get", "/portal/home", self.parent).json()
        self.assertEqual([(row["title"], row["role"], row["member_id"]) for row in home["coaching"]], [("Coached practice", "Head coach", str(self.viewer.pk))])
        self.assertEqual(self.call("get", f"/portal/events/{coached.pk}", self.parent).status_code, 200)
        self.assertEqual(self.call("get", f"/portal/events/{coached.pk}", self.stranger).status_code, 404)
        # Asked to answer it as well (they also play): the answer replaces the staff row.
        with schema_context(self.club.schema_name):
            Attendance.objects.get_or_create(event=coached, member=self.viewer)
        self.assertEqual(self.call("get", "/portal/home", self.parent).json()["coaching"], [])
        self.assertEqual(self.feed(token).content.decode().count("BEGIN:VEVENT"), 4)

    def test_one_entry_per_event_for_the_whole_family(self):
        with schema_context(self.club.schema_name):
            second = Member.objects.create(first_name="Lotte", last_name="Player")
            FamilyMembership.objects.create(family=Family.objects.get(name="Family"), member=second, role=Role.CHILD)
            start = timezone.now() + datetime.timedelta(days=8)
            event = Event.objects.create(title="Family cup", kind="game", start=start, gathering=start - datetime.timedelta(minutes=45), end=start + datetime.timedelta(hours=2))
            for member, status in ((self.viewer, "present"), (self.child, "no_response"), (second, "absent")):
                Attendance.objects.update_or_create(event=event, member=member, defaults={"status": status})
            kids = Event.objects.create(title="Kids only", kind="training", start=start + datetime.timedelta(days=1))
            for member in (self.child, second):
                Attendance.objects.update_or_create(event=kids, member=member)
        token = self.call("put", "/portal/me/calendar-feed", self.parent).json()["url_token"]
        text = self.feed(token).content.decode().replace("\r\n ", "")
        self.assertEqual(text.count("SUMMARY:Family cup"), 1)
        self.assertEqual(text.count(f"UID:{event.pk}@"), 1)
        block = next(part for part in text.split("BEGIN:VEVENT") if "Family cup" in part)
        self.assertIn("SUMMARY:Family cup\r\n", block)  # the viewer is part of it: no names in the title
        self.assertIn("Gathering: ", block)
        description = block.split("DESCRIPTION:")[1].split("\r\n")[0]
        self.assertIn(f"{self.viewer.first_name}: Present", description)
        self.assertIn("Kiddo: No response", description)
        self.assertIn("Lotte: Absent", description)
        self.assertEqual(block.count("BEGIN:VALARM"), 1)
        self.assertIn("TRIGGER:-PT105M", block)  # an hour before the 45-minute-early gathering
        self.assertIn("SUMMARY:Kids only (Kiddo\\, Lotte)", text)  # only children: their names say whose it is

    def test_calendar_can_start_at_the_gathering_time(self):
        with schema_context(self.club.schema_name):
            start = timezone.now().replace(microsecond=0) + datetime.timedelta(days=9)
            event = Event.objects.create(title="Away game", kind="game", start=start, gathering=start - datetime.timedelta(minutes=45), end=start + datetime.timedelta(hours=2))
            Attendance.objects.update_or_create(event=event, member=self.viewer)
        token = self.call("put", "/portal/me/calendar-feed", self.parent).json()["url_token"]

        def block():
            text = self.feed(token).content.decode().replace("\r\n ", "")
            return next(part for part in text.split("BEGIN:VEVENT") if "Away game" in part)

        stamp = lambda value: value.astimezone(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")  # noqa: E731
        self.assertIn(f"DTSTART:{stamp(start)}", block())
        self.assertIn("TRIGGER:-PT105M", block())
        reply = Client().patch(f"/api/v1/portal/me/profile/{self.viewer.pk}", data={"calendar_from_gathering": True}, content_type="application/json", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=self.token(self.parent))
        self.assertEqual((reply.status_code, reply.json()["calendar_from_gathering"]), (200, True))
        after = block()
        self.assertIn(f"DTSTART:{stamp(start - datetime.timedelta(minutes=45))}", after)
        self.assertIn(f"DTEND:{stamp(start + datetime.timedelta(hours=2))}", after)
        self.assertIn("TRIGGER:-PT60M", after)  # still an hour before the entry begins
        self.assertIn("Start: ", after.replace("\\n", "\n"))
        # An event without a gathering time is unchanged, and only the person themself can switch it.
        self.assertIn(f"DTSTART:{stamp(self.kid_event.start)}", self.feed(token).content.decode())
        denied = Client().patch(f"/api/v1/portal/me/profile/{self.child.pk}", data={"calendar_from_gathering": True}, content_type="application/json", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=self.token(self.parent))
        self.assertEqual(denied.status_code, 403)

    def test_co_parent_events_only_when_they_share(self):
        partner_user = make_user("partner@feed.test")
        self.club.add_user(partner_user)
        partner = ensure_member_for_user(self.club, partner_user)
        with schema_context(self.club.schema_name):
            FamilyMembership.objects.create(family=Family.objects.get(name="Family"), member=partner, role=Role.PARENT)
            game = Event.objects.create(title="Partner game", kind="game", start=timezone.now() + datetime.timedelta(days=6))
            answer, _ = Attendance.objects.get_or_create(event=game, member=partner)
        token = self.call("put", "/portal/me/calendar-feed", self.parent).json()["url_token"]

        def patch(member, user, value):
            return Client().patch(f"/api/v1/portal/me/profile/{member.pk}", data={"share_calendar": value}, content_type="application/json", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=self.token(user))

        # Off by default.
        self.assertNotIn("Partner game", self.feed(token).content.decode())
        self.assertEqual(self.call("get", "/portal/home", self.parent).json()["shared"], {"people": [], "events": []})
        # Nobody can switch it on for someone else.
        self.assertEqual(patch(partner, self.parent, True).status_code, 404)
        self.assertEqual(patch(self.child, self.parent, True).status_code, 403)

        self.assertEqual(patch(partner, partner_user, True).status_code, 200)
        text = self.feed(token).content.decode().replace("\r\n ", "")
        block = next(part for part in text.split("BEGIN:VEVENT") if "Partner game" in part)
        self.assertIn(f"SUMMARY:Partner game ({partner.first_name})", block)
        self.assertNotIn("BEGIN:VALARM", block)
        home = self.call("get", "/portal/home", self.parent).json()
        self.assertEqual([(row["title"], row["status"]) for row in home["shared"]["events"]], [("Partner game", "no_response")])
        # Calendar only: not one of the family's answers, no details, no replying.
        self.assertNotIn("Partner game", [row["title"] for row in home["events"]])
        self.assertEqual(self.call("get", f"/portal/events/{game.pk}", self.parent).status_code, 404)
        reply = Client().post(f"/api/v1/portal/attendance/{answer.pk}", data={"status": "present"}, content_type="application/json", HTTP_HOST=self.host, HTTP_X_SESSION_TOKEN=self.token(self.parent))
        self.assertEqual(reply.status_code, 404)

    def test_feed_has_own_and_childrens_events_only(self):
        token = self.call("put", "/portal/me/calendar-feed", self.parent).json()["url_token"]
        response = self.feed(token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, max-age=300")
        self.assertTrue(response["Content-Type"].startswith("text/calendar"))
        text = response.content.decode().replace("\r\n ", "")
        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n"))
        self.assertEqual(text.count("BEGIN:VEVENT"), 3)
        self.assertIn("SUMMARY:Own\\, training\\; evening\r\n", text)  # own events carry no name suffix
        self.assertIn("SUMMARY:Kid game (Kiddo)\r\n", text)
        self.assertIn("LOCATION:Sporthal\\, Straat 1\\, 9000 Gent\r\n", text)
        self.assertIn("Bring water\\nand a towel", text)
        self.assertIn("Answer: Present", text)
        self.assertIn("Gathering: ", text)
        self.assertIn("TRIGGER:-PT90M", text)  # 60 minutes before a gathering that is itself 30 minutes before the start
        self.assertIn("TRIGGER:-PT60M", text)  # 60 minutes before the start of an event without gathering time
        self.assertIn("STATUS:CANCELLED", text)
        self.assertEqual(text.count("BEGIN:VALARM"), 2)  # none for the cancelled one
        self.assertNotIn("Not for this family", text)
        self.assertNotIn("Long ago", text)
        self.assertIn(f"UID:{self.kid_event.pk}@", text)
        kid = text.split("SUMMARY:Kid game (Kiddo)")[0].split("BEGIN:VEVENT")[-1]
        start = next(line for line in kid.split("\r\n") if line.startswith("DTSTART:"))[8:]
        end = next(line for line in kid.split("\r\n") if line.startswith("DTEND:"))[6:]
        self.assertEqual(datetime.datetime.strptime(end, "%Y%m%dT%H%M%SZ") - datetime.datetime.strptime(start, "%Y%m%dT%H%M%SZ"), datetime.timedelta(hours=2))

    def test_another_account_sees_none_of_it(self):
        token = self.call("put", "/portal/me/calendar-feed", self.stranger).json()["url_token"]
        text = self.feed(token).content.decode()
        self.assertEqual(text.count("BEGIN:VEVENT"), 0)

    def test_long_lines_are_folded_within_75_octets(self):
        folded = _fold("DESCRIPTION:" + "é" * 80)
        self.assertTrue(all(len(line.encode()) <= 75 for line in folded.split("\r\n")))
        self.assertEqual(folded.replace("\r\n ", ""), "DESCRIPTION:" + "é" * 80)
