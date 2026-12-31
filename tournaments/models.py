"""Home-tournament hosting: flexible-format brackets, multi-field scheduling,
guest-team registration, and volunteer shift sign-up -- one per-club,
feature-flagged app. See the design spec (branch: tournaments) for the full
rationale; each model below cites the existing convention it mirrors.

Gated by the "tournaments" waffle flag (features.models.Flag, per-club like
"shop"/"evaluations"/"officials") -- seeded disabled everywhere by this app's
0002 migration, same as evaluations/migrations/0002_create_evaluations_flag.py.
"""

import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import connection, models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from formbuilder.models import unique_slug
from rosterchief.base import UUIDModel


def _generate_status_token() -> str:
    return secrets.token_urlsafe(32)


class Tournament(UUIDModel):
    """The aggregate root -- one home tournament. ``event`` is an optional
    link to a real calendar Event (kind=TOURNAMENT, which already exists and
    already treats a home tournament like a home game for referee/official
    eligibility) so the tournament can show on the club calendar and inherit
    that tooling for free; individual Match rows below deliberately stay
    lightweight, not one Event each."""

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        PUBLISHED = "published", _("Published")
        IN_PROGRESS = "in_progress", _("In progress")
        COMPLETED = "completed", _("Completed")
        CANCELLED = "cancelled", _("Cancelled")

    name = models.CharField(_("name"), max_length=255)
    slug = models.SlugField(_("slug"), max_length=255, unique=True, blank=True)

    season = models.ForeignKey("events.Season", on_delete=models.PROTECT, related_name="tournaments", verbose_name=_("season"))
    start_date = models.DateField(_("start date"))
    end_date = models.DateField(_("end date"))
    status = models.CharField(
        _("status"),
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        help_text=_("Draft: hidden from the public list, link still works. Published: listed publicly. In progress / Completed: informational once the tournament is underway or done. Cancelled: hidden and closed to entries."),
    )
    #: A manual override, independent of ``status`` -- publishing a
    #: tournament (making its page and registration form public) and
    #: registration actually still being open are two different questions:
    #: a club may want to close entries early (full, deadline passed)
    #: without touching ``status`` at all. ``accepts_registrations`` below
    #: is what everything else should actually check.
    registration_open = models.BooleanField(_("registration open"), default=True, help_text=_("Turn off to stop accepting new entries even while the tournament is still published -- e.g. once it's full."))
    #: A soft cap, checked live against non-withdrawn TournamentTeam rows
    #: (see ``accepts_registrations`` below) rather than by flipping
    #: ``registration_open`` itself -- so a withdrawal automatically
    #: reopens a slot without staff having to remember to toggle anything
    #: back on. Blank means uncapped.
    max_teams = models.PositiveSmallIntegerField(_("maximum teams"), null=True, blank=True, help_text=_("Registration closes automatically once this many teams are approved. Leave blank for no cap."))
    #: A soft, read-time-only flag -- never enforced anywhere (a registering
    #: team can still submit a player outside the range, "no warning" is the
    #: whole point), just something staff can spot and check on the Teams
    #: list / roster screen. Expressed as birth years rather than ages: a
    #: tournament's age group ("born 2014 or later") is defined by the
    #: calendar year, not by how old someone happens to be on the start date.
    earliest_birth_year = models.PositiveSmallIntegerField(_("earliest birth year"), null=True, blank=True, help_text=_("Players born before this year are flagged for staff to check, never blocked. Leave blank for no limit."))
    latest_birth_year = models.PositiveSmallIntegerField(_("latest birth year"), null=True, blank=True, help_text=_("Players born after this year are flagged for staff to check, never blocked. Leave blank for no limit."))

    class LunchMode(models.TextChoices):
        NONE = "none", _("No lunch")
        OPTIONAL = "optional", _("Optional")
        MANDATORY = "mandatory", _("Mandatory")

    #: A partial amount due to secure a spot, distinct from the full
    #: ``entry_fee_amount`` -- both are informational for staff to track
    #: against ``TournamentTeam.payment_status`` by hand (no invoice/payment
    #: machinery here, unlike club.models.DuesInvoice's own fee flow; a home
    #: tournament's entry fee is typically settled by bank transfer or cash
    #: on the day, not through this platform).
    deposit_amount = models.DecimalField(
        _("deposit amount"), max_digits=8, decimal_places=2, null=True, blank=True, help_text=_("A partial amount due to secure a spot, ahead of the full entry fee. Leave blank if this tournament doesn't collect a separate deposit.")
    )
    entry_fee_amount = models.DecimalField(_("entry fee"), max_digits=8, decimal_places=2, null=True, blank=True, help_text=_("The full amount a team owes to take part. Leave blank if entry is free."))
    lunch_mode = models.CharField(
        _("lunch"), max_length=10, choices=LunchMode.choices, default=LunchMode.NONE, help_text=_("Optional: each player/staff member picks which tournament days they need lunch on. Mandatory: lunch is included for everyone, every day.")
    )
    lunch_price_per_day = models.DecimalField(_("lunch price per day"), max_digits=6, decimal_places=2, null=True, blank=True, help_text=_("Per person, per day -- shown alongside a team's lunch picks so staff can work out what's owed."))
    #: Purely a display/calculation toggle for the status page's own "amount
    #: still owed" figure (see TournamentRegistrationStatusView._amount_owed)
    #: -- clubs genuinely differ here: some fold lunch into the one transfer
    #: a team sends for its entry fee, others collect it separately (cash on
    #: the day, a different channel entirely). Doesn't affect anything else
    #: (payment_status stays one manually-set status either way).
    lunch_billed_with_fee = models.BooleanField(_("bill lunch with the entry fee"), default=True, help_text=_("On: lunch is added to the entry fee/deposit total below. Off: lunch is collected separately, and left out of that total."))
    #: Lunch scheduling (``tournaments.services.lunch_schedule``): how long one
    #: sitting lasts, the breathing room a team needs around its sitting, how
    #: many teams eat at once and the pause between two sittings.
    lunch_duration_minutes = models.PositiveSmallIntegerField(_("lunch duration (minutes)"), default=30)
    lunch_gap_before_minutes = models.PositiveSmallIntegerField(_("minutes between a game and lunch"), default=15, help_text=_("The least time between the end of a team's game and the start of its lunch."))
    lunch_gap_after_minutes = models.PositiveSmallIntegerField(_("minutes between lunch and a game"), default=15, help_text=_("The least time between the end of a team's lunch and the start of its next game."))
    lunch_capacity_teams = models.PositiveSmallIntegerField(_("teams per sitting"), default=2, help_text=_("How many teams can eat at the same time."))
    lunch_location = models.CharField(_("lunch location"), max_length=255, blank=True, help_text=_("Where the teams eat, e.g. \"Club cafeteria\". Shown on the lunch blocks and the lunch PDFs."))
    lunch_interval_minutes = models.PositiveSmallIntegerField(_("minutes between sittings"), default=10, help_text=_("The time between one sitting ending and the next one starting."))
    #: Shown on both the public tournament page and the registration page
    #: itself -- "who do I email about this tournament", distinct from a
    #: registering team's own ``foreign_contact_email`` (who the club should
    #: reach *them* at). One tournament-wide address, not per-team.
    contact_email = models.EmailField(_("contact email"), blank=True, help_text=_("Shown publicly on the tournament and registration pages, for questions about this tournament."))
    #: Markdown source, rendered through news.services.render_body_html
    #: wherever it's actually shown -- the same "one render function, called
    #: everywhere, never raw source" discipline that module's own docstring
    #: describes for News.
    description = models.TextField(
        _("description"),
        blank=True,
        help_text=_("Supports Markdown: **bold**, *italic*, [link text](https://example.com), # heading, - list item, 1. numbered item, ```code```. Rendered to HTML on the public tournament page."),
    )

    event = models.OneToOneField("events.Event", on_delete=models.SET_NULL, null=True, blank=True, related_name="tournament", verbose_name=_("calendar event"))
    #: The host club's own team playing in its own tournament -- set at
    #: creation (or added later from Settings), auto-added to Teams and
    #: never billed (tournaments.services.registration.ensure_home_team,
    #: called from TournamentCreateView/TournamentUpdateView.form_valid),
    #: with its own auto-created ``event`` so normal RSVP/signup decides its
    #: roster instead of a snapshot -- see TournamentRosterEntry's own
    #: "always live for a home team" signal (tournaments/signals.py).
    #: SET_NULL rather than PROTECT: the club deleting/reassigning this team
    #: shouldn't be blocked by a past tournament still pointing at it, and
    #: the already-created TournamentTeam/roster stand on their own either
    #: way (unaffected by home_team going blank afterwards).
    home_team = models.ForeignKey(
        "teams.Team",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="home_tournaments",
        verbose_name=_("home team"),
        help_text=_("Your own team playing in this tournament. Automatically added to Teams (can't be withdrawn), marked fully paid, and given its own calendar event so normal sign-up decides its roster."),
    )
    #: The starting point every "Generate schedule" run pre-fills its own
    #: match-duration input from -- still overridable per run (see
    #: TournamentAllocateScheduleView), this is just what staff don't have
    #: to type in again every time. Mirrors
    #: tournaments.services.scheduling.DEFAULT_MATCH_DURATION's own 45-minute
    #: assumption, now a real per-tournament setting instead of a hardcoded
    #: module constant.
    #: The standing gap between two matches on a field, which break rules then replace or add to.
    default_gap_minutes = models.PositiveSmallIntegerField(_("gap between matches (minutes)"), default=5, help_text=_("The time left between two matches on a field. A break rule can replace it or add to it."))
    rules_markdown = models.TextField(_("rules"), blank=True, help_text=_("The tournament rules as Markdown, shown on the public tournament page."))
    rules_file = models.FileField(
        _("rules document"), upload_to="tournaments/rules", blank=True, validators=[FileExtensionValidator(allowed_extensions=["pdf", "doc", "docx", "odt"])],
        help_text=_("The rules as a document to download (PDF, Word or OpenDocument), shown on the public tournament page."),
    )
    use_club_sponsors = models.BooleanField(_("show the club's sponsors"), default=True, help_text=_("Show the club's active sponsors on the public tournament page, next to the tournament's own."))

    class ClockDirection(models.TextChoices):
        UP = "up", _("counting up")
        DOWN = "down", _("counting down")

    clock_direction = models.CharField(
        _("game clock"), max_length=4, choices=ClockDirection.choices, default=ClockDirection.UP,
        help_text=_("Whether the game clock counts up from 0:00 or down to 0:00. Decides what time staff enter for an event on the game timeline."),
    )  # fmt: skip
    default_match_duration_minutes = models.PositiveSmallIntegerField(_("default match duration (minutes)"), default=45, help_text=_("How long a single match is assumed to run. Pre-fills the “Generate schedule” form -- still adjustable per run."))
    #: Set by ``tournaments.services.scheduling.reschedule_match`` on every
    #: manual hand-move (the schedule table's inline form, or a board-view
    #: drag), cleared the next time ``allocate_schedule``/``clear_schedule``
    #: runs -- drives the Schedule tab's own "you moved a match by hand --
    #: run Generate schedule to replan the rest around it" banner, so staff
    #: can make several manual tweaks first and only regenerate once.
    schedule_needs_regeneration = models.BooleanField(_("schedule needs regeneration"), default=False, help_text=_("Set automatically when a match is manually rescheduled; cleared the next time Generate schedule runs."))

    #: Referee planning (``tournaments.services.referees``): how many referees a game needs, and the rest every referee in the pool gets.
    referees_per_match = models.PositiveSmallIntegerField(_("referees per game"), default=2)
    referee_max_consecutive = models.PositiveSmallIntegerField(_("games in a row"), default=2, help_text=_("The most games a referee does in a row before getting a break."))
    referee_break_minutes = models.PositiveSmallIntegerField(_("referee break (minutes)"), default=30, help_text=_("The least free time that counts as a break. Games closer together than this count as in a row."))
    referee_fee = models.DecimalField(_("referee fee"), max_digits=6, decimal_places=2, default=0)
    referee_turnaround_minutes = models.PositiveSmallIntegerField(_("minutes between two games of a referee"), default=0, help_text=_("The least time between the end of one game and the start of the next for the same referee."))

    class Meta:
        verbose_name = _("tournament")
        verbose_name_plural = _("tournaments")
        ordering = ["-start_date"]
        constraints = []

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, self.name, fallback="tournament")
        super().save(*args, **kwargs)

    @property
    def accepts_registrations(self) -> bool:
        """Whether a new team can apply right now -- the status (only DRAFT/
        PUBLISHED even have a registration concept at all; once a tournament
        is under way, finished, or cancelled there's nothing left to
        register for), the manual ``registration_open`` toggle, and (when
        set) ``max_teams`` all have to agree. The one thing every public
        "Register" CTA and the registration view itself should check, so
        they can never disagree about whether entries are actually open.

        The capacity check is computed live against non-withdrawn
        ``TournamentTeam`` rows rather than persisted anywhere, so a later
        withdrawal (freeing a slot) or a raised ``max_teams`` is reflected
        immediately without anything else having to notice and react."""
        if self.status not in (self.Status.DRAFT, self.Status.PUBLISHED) or not self.registration_open:
            return False
        return not self.is_full

    @property
    def is_full(self) -> bool:
        """Whether ``max_teams`` teams are already in: withdrawn teams don't count, so a withdrawal or a deletion frees a place."""
        return self.max_teams is not None and self.teams.filter(withdrawn_at__isnull=True).count() >= self.max_teams

    @property
    def location(self):
        """Where this tournament is actually played -- the linked Event's
        own location if one is set, otherwise the club's home ground. Not a
        field of its own: a tournament's venue is exactly whichever of those
        two already-real things applies, and duplicating it here would just
        be one more place to get out of sync with the Event or the club's
        own ground. Local import, not a top-level one -- every other
        cross-app reference in this file is a lazy string FK for the same
        reason (avoiding import-order coupling to the events app)."""
        from events.models import Location

        if self.event_id is not None and self.event.location_id is not None:
            return self.event.location
        return Location.objects.filter(is_home=True).first()

    @property
    def public_key(self) -> str:
        """``<year>/<slug>``: the tail of the public address, e.g. ``2026/summer-cup``."""
        return f"{self.start_date.year}/{self.slug}"

    @property
    def public_path(self) -> str:
        """The public address of the tournament's pages on the club site: ``/tournaments/<year>/<slug>``."""
        return f"/tournaments/{self.public_key}"

    def date_range(self) -> list:
        """Every calendar day this tournament is played on -- e.g. the
        roster's per-day lunch picker only ever offers days the tournament
        is actually on. The days need not be consecutive: a tournament can
        run on a Saturday and the Sunday a week later. A tournament without
        ``days`` rows (created before they existed) falls back to every day
        between ``start_date`` and ``end_date``."""
        dates = list(self.days.order_by("date").values_list("date", flat=True)) if self.pk else []
        return dates or [self.start_date + timedelta(days=offset) for offset in range((self.end_date - self.start_date).days + 1)]

    def first_start_and_last_end(self):
        """(first day's start, last day's end) as naive datetimes -- the span the linked calendar event covers -- or ``None`` without days."""
        days = list(self.days.order_by("date"))
        if not days:
            return None
        return datetime.combine(days[0].date, days[0].starts_at), datetime.combine(days[-1].date, days[-1].ends_at)

    def birth_year_out_of_range(self, date_of_birth) -> bool:
        """Whether a player born on ``date_of_birth`` falls outside
        ``[earliest_birth_year, latest_birth_year]`` -- a single shared home
        for the Teams list, roster screen and registration flags. Always
        ``False`` when there's no birth date to check or neither bound is
        set."""
        if date_of_birth is None:
            return False
        if self.earliest_birth_year is not None and date_of_birth.year < self.earliest_birth_year:
            return True
        return self.latest_birth_year is not None and date_of_birth.year > self.latest_birth_year

    def clean(self):
        if self.earliest_birth_year is not None and self.latest_birth_year is not None and self.earliest_birth_year > self.latest_birth_year:
            raise ValidationError({"latest_birth_year": _("Must be the same as or after the earliest birth year.")})
        if self.event_id is not None:
            if self.event.season_id is not None and self.event.season_id != self.season_id:
                raise ValidationError({"event": _("Must belong to the same season.")})


def tournament_field_availability_default():
    """Empty per-day availability list -- see TournamentField.availability."""
    return []


class TournamentSponsor(UUIDModel):
    """A sponsor of this tournament only (the club's own sponsors are ``sponsoring.Sponsor``). Not itself club-scoped -- its club is reached
    through ``tournament``."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="sponsors", verbose_name=_("tournament"))
    name = models.CharField(_("name"), max_length=255)
    logo = models.ImageField(_("logo"), upload_to="tournaments/sponsors", blank=True)
    url = models.URLField(_("URL"), blank=True)
    position = models.PositiveSmallIntegerField(_("position"), default=0)

    class Meta:
        verbose_name = _("tournament sponsor")
        verbose_name_plural = _("tournament sponsors")
        ordering = ["position", "created"]

    def __str__(self):
        return self.name


class TournamentDay(UUIDModel):
    """One day the tournament is played on, with its own opening hours. The tournament's ``start_date``/``end_date`` are the first and
    last of these, and its calendar event runs from the first day's start to the last day's end."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="days", verbose_name=_("tournament"))
    date = models.DateField(_("date"))
    starts_at = models.TimeField(_("starts at"))
    ends_at = models.TimeField(_("ends at"))
    #: The window lunch sittings are planned in; both blank means no lunch that day. Need not lie inside the opening hours.
    lunch_start = models.TimeField(_("lunch starts"), null=True, blank=True)
    lunch_end = models.TimeField(_("lunch ends"), null=True, blank=True)

    class Meta:
        verbose_name = _("tournament day")
        verbose_name_plural = _("tournament days")
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(fields=["tournament", "date"], name="unique_tournament_day_date"),
            models.CheckConstraint(condition=Q(ends_at__gt=models.F("starts_at")), name="tournament_day_ends_after_start"),
            models.CheckConstraint(
                condition=(Q(lunch_start__isnull=True, lunch_end__isnull=True) | Q(lunch_start__isnull=False, lunch_end__isnull=False, lunch_end__gt=models.F("lunch_start"))), name="tournament_day_lunch_window_valid"
            ),
        ]

    def __str__(self):
        return f"{self.date} {self.starts_at:%H:%M}-{self.ends_at:%H:%M}"


class TournamentField(UUIDModel):
    """One bookable playing surface for a tournament's own duration -- not the
    same thing as ``events.Location`` (one permanent venue record per club,
    no sub-surface or availability-window concept), so a 3-pitch tournament
    needs its own resource rather than three fake Locations. Not itself
    club-scoped -- its club is reached through ``tournament``, same
    reasoning as ``club.models.FeePayment``.

    No location of its own -- a field's venue is just wherever the
    tournament itself is played (``Tournament.location``); every field in a
    tournament sharing one venue is the common case, and a per-field
    override was one more place for staff to have to get right (and
    possibly disagree with the tournament's own location) for a shape that
    almost never comes up in practice.

    ``availability`` is a list of per-day windows rather than one start/end
    pair, so a multi-day tournament can open a field at different hours on
    different days: ``[{"date": "2026-09-19", "start": "08:00", "end": "20:00"}, ...]``.
    """

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="fields", verbose_name=_("tournament"))
    name = models.CharField(_("name"), max_length=255)
    availability = models.JSONField(_("availability"), default=tournament_field_availability_default, blank=True, help_text=_('Per-day windows, e.g. [{"date": "2026-09-19", "start": "08:00", "end": "20:00"}].'))

    class Meta:
        verbose_name = _("tournament field")
        verbose_name_plural = _("tournament fields")
        ordering = ["tournament", "name"]

    def __str__(self):
        return f"{self.tournament} - {self.name}"


class BreakRule(UUIDModel):
    """One rule in a tournament's break policy -- e.g. "5 minutes between any
    two games" (the mandatory default every tournament falls back to when no
    rule fires, enforced in ``tournaments.services.scheduling``, not stored
    as a row itself) plus "every 3rd game on Field 2 needs 15 minutes
    instead" or "no games 12:00-13:00, any field". Not itself club-scoped --
    its club is reached through ``tournament``.

    Rules are evaluated in ``priority`` order (lower first), first match
    wins, same "ordered list, first match wins, mandatory fallback" shape as
    a firewall ruleset -- there is no single query that expresses "the right
    gap for this candidate slot," so this is deliberately a rule *engine*
    the scheduler consults, not a field on ``TournamentField`` itself.

    ``field`` null means tournament-wide (applies to every field); set means
    that one field only. Exactly one of the trigger-specific field groups
    below is meaningful, selected by ``trigger_type`` -- enforced in
    ``clean()`` rather than a ``CheckConstraint`` (four-way, more than any
    existing xor pair in this codebase, same reasoning ``Match.clean()``
    gives for its own three-way per-side check).
    """

    class TriggerType(models.TextChoices):
        GAME_COUNT = "game_count", _("every N games on this field")
        ELAPSED_TIME = "elapsed_time", _("every N minutes of play on this field")
        ROUND_BOUNDARY = "round_boundary", _("after a specific round finishes on this field")
        CLOCK_WINDOW = "clock_window", _("blackout window (no games may overlap it)")

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="break_rules", verbose_name=_("tournament"))
    field = models.ForeignKey(TournamentField, on_delete=models.CASCADE, null=True, blank=True, related_name="break_rules", verbose_name=_("field"), help_text=_("Left blank to apply to every field."))
    trigger_type = models.CharField(_("trigger"), max_length=20, choices=TriggerType.choices)

    # GAME_COUNT
    trigger_every_n_games = models.PositiveSmallIntegerField(_("every N games"), null=True, blank=True)
    # ELAPSED_TIME
    trigger_every_n_minutes = models.PositiveSmallIntegerField(_("every N minutes of play"), null=True, blank=True)
    # ROUND_BOUNDARY
    trigger_after_round_number = models.PositiveSmallIntegerField(_("after round number"), null=True, blank=True)
    # CLOCK_WINDOW
    trigger_window_start = models.TimeField(_("blackout start"), null=True, blank=True)
    trigger_window_end = models.TimeField(_("blackout end"), null=True, blank=True)

    #: Minutes to insert before the next game. Meaningless (left null) for
    #: CLOCK_WINDOW, which is a hard exclusion band, not a gap to add.
    gap_minutes = models.PositiveSmallIntegerField(_("gap (minutes)"), null=True, blank=True)
    #: True: this gap stands in place of the tournament's own mandatory
    #: default gap. False: it's additive, inserted on top of the default.
    replaces_default_gap = models.BooleanField(_("replaces the default gap"), default=True)
    priority = models.PositiveSmallIntegerField(_("priority"), default=0, help_text=_("Lower runs first; the first matching rule wins."))

    class Meta:
        verbose_name = _("break rule")
        verbose_name_plural = _("break rules")
        ordering = ["tournament", "priority"]

    def __str__(self):
        return f"{self.tournament} - {self.get_trigger_type_display()}"

    def clean(self):
        errors = {}
        if self.trigger_type == self.TriggerType.GAME_COUNT:
            if not self.trigger_every_n_games:
                errors["trigger_every_n_games"] = _("Required for this trigger.")
        elif self.trigger_type == self.TriggerType.ELAPSED_TIME:
            if not self.trigger_every_n_minutes:
                errors["trigger_every_n_minutes"] = _("Required for this trigger.")
        elif self.trigger_type == self.TriggerType.ROUND_BOUNDARY:
            if not self.trigger_after_round_number:
                errors["trigger_after_round_number"] = _("Required for this trigger.")
        elif self.trigger_type == self.TriggerType.CLOCK_WINDOW:
            if not self.trigger_window_start or not self.trigger_window_end:
                errors["trigger_window_start"] = _("Both a start and an end are required for this trigger.")
            elif self.trigger_window_end <= self.trigger_window_start:
                errors["trigger_window_end"] = _("Must be after the start.")

        if self.trigger_type != self.TriggerType.CLOCK_WINDOW and not self.gap_minutes:
            errors["gap_minutes"] = _("Required for every trigger except a blackout window.")

        if errors:
            raise ValidationError(errors)

    @property
    def display_summary(self) -> str:
        """Plain-language description of what this rule does -- e.g. "Field
        2: every 3 games, 15 minute gap (replaces default)" -- shown on the
        Fields & stages tab instead of a raw field dump, the same "list is a
        summary, editing is a modal" idiom this app already uses for
        break-rule-adjacent Fields/Stages lists."""
        scope = self.field.name if self.field_id else str(_("every field"))
        if self.trigger_type == self.TriggerType.CLOCK_WINDOW:
            return _("%(scope)s: no games %(start)s-%(end)s") % {
                "scope": scope,
                "start": self.trigger_window_start.strftime("%H:%M"),
                "end": self.trigger_window_end.strftime("%H:%M"),
            }

        if self.trigger_type == self.TriggerType.GAME_COUNT:
            trigger = ngettext("every %(n)d game", "every %(n)d games", self.trigger_every_n_games or 0) % {"n": self.trigger_every_n_games}
        elif self.trigger_type == self.TriggerType.ELAPSED_TIME:
            trigger = _("every %(n)d minutes of play") % {"n": self.trigger_every_n_minutes}
        else:
            trigger = _("after round %(n)d") % {"n": self.trigger_after_round_number}

        gap = ngettext("%(n)d minute gap", "%(n)d minutes gap", self.gap_minutes or 0) % {"n": self.gap_minutes}
        mode = _("replaces default") if self.replaces_default_gap else _("added on top of default")
        return f"{scope}: {trigger}, {gap} ({mode})"


def _generate_scorekeeper_pin() -> str:
    return f"{secrets.randbelow(10**6):06d}"


class TournamentScorekeeper(UUIDModel):
    """The link that lets someone without an account keep score on one field (``tournaments.services.scorekeeper``). Deleting the row
    revokes the link and every session opened with it. The PIN is stored readable on purpose: organisers look it up on the day."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="scorekeepers", verbose_name=_("tournament"))
    field = models.OneToOneField("TournamentField", on_delete=models.CASCADE, related_name="scorekeeper", verbose_name=_("field"))
    token = models.CharField(_("token"), max_length=64, unique=True, default=_generate_status_token, editable=False)
    pin = models.CharField(_("PIN"), max_length=6, default=_generate_scorekeeper_pin, editable=False)

    class Meta:
        verbose_name = _("scorekeeper link")
        verbose_name_plural = _("scorekeeper links")


class TournamentStage(UUIDModel):
    """One phase of a tournament's format -- "Group Stage", then "Final Four".
    Not itself club-scoped -- its club is reached through ``tournament``.

    ``format`` plus ``config`` (a JSON blob for format-specific parameters:
    Swiss round count, group size, seeding method, best-of) is deliberately
    one shape for every format instead of a schema per format -- the same
    "enum + flexible JSON" idiom already used by
    ``club.models.OnboardingRequirement.blocked_event_kinds`` and
    ``events.models.EventSeries.excluded_dates``. ``standings_config`` (points
    per win/draw/loss, tie-break order) lives per-stage rather than
    per-tournament since a group stage and a Swiss stage in the same
    tournament plausibly need different rules.
    """

    class Format(models.TextChoices):
        ROUND_ROBIN = "round_robin", _("Round robin")
        GROUPS = "groups", _("Groups")
        SINGLE_ELIM = "single_elim", _("Single elimination")
        DOUBLE_ELIM = "double_elim", _("Double elimination")
        SWISS = "swiss", _("Swiss")
        CUSTOM = "custom", _("Custom")

    class Status(models.TextChoices):
        PENDING = "pending", _("pending")
        ACTIVE = "active", _("active")
        COMPLETE = "complete", _("complete")

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="stages", verbose_name=_("tournament"))
    name = models.CharField(_("name"), max_length=255)
    sequence = models.PositiveSmallIntegerField(_("sequence"), default=0)
    format = models.CharField(_("format"), max_length=20, choices=Format.choices)
    status = models.CharField(_("status"), max_length=10, choices=Status.choices, default=Status.PENDING)
    config = models.JSONField(_("configuration"), default=dict, blank=True, help_text=_("Format-specific parameters (round count, group size, seeding method, ...)."))
    standings_config = models.JSONField(_("standings configuration"), default=dict, blank=True, help_text=_('Points/tie-break rules for this stage, e.g. {"points": {"win": 3, "draw": 1, "loss": 0}, "tiebreakers": ["goal_diff", "goals_for"]}.'))

    class Meta:
        verbose_name = _("tournament stage")
        verbose_name_plural = _("tournament stages")
        ordering = ["tournament", "sequence"]

    def __str__(self):
        return f"{self.tournament} - {self.name}"

    @property
    def is_knockout(self) -> bool:
        return self.format in (self.Format.SINGLE_ELIM, self.Format.DOUBLE_ELIM)

    @property
    def ranks_as_one_group(self) -> bool:
        """A table stage without groups (round robin, Swiss, custom): for seeding and "next phase" the whole stage is one group. That
        group is a placeholder, made when a later stage is first seeded from it; no match is ever assigned to it."""
        return not self.is_knockout and self.format != self.Format.GROUPS

    @property
    def is_finished(self) -> bool:
        """Every game is played, and a Swiss stage has had all its rounds."""
        matches = list(self.matches.values_list("status", "round_number"))
        if not matches or any(status != Match.Status.COMPLETE for status, _round in matches):
            return False
        return self.format != self.Format.SWISS or len({number for _status, number in matches}) >= int((self.config or {}).get("rounds") or 0)

    @property
    def allows_draws(self) -> bool:
        """Whether a game of this stage may end level. A knockout never can (someone has to advance); a table stage can unless its
        setting says otherwise."""
        return not self.is_knockout and (self.config or {}).get("allow_draws", True)

    @property
    def is_two_legged(self) -> bool:
        """Knockout ties played back and forth: two games per tie, the two scores added together."""
        return self.is_knockout and bool((self.config or {}).get("two_legged"))

    @property
    def plays_return_games(self) -> bool:
        """Home and away in a table stage: every pairing is two separate games with the sides swapped, each counting on its own
        (unlike ``is_two_legged``, where a knockout tie adds them up). Not for custom stages, whose games are added by hand."""
        return not self.is_knockout and self.format != self.Format.CUSTOM and bool((self.config or {}).get("two_legged"))

    @property
    def match_minutes(self) -> int:
        """How long a game of this stage takes: its own setting, else the tournament's default."""
        return int((self.config or {}).get("match_duration_minutes") or self.tournament.default_match_duration_minutes)

    @property
    def uses_penalty_shots(self) -> bool:
        """Whether a level game is decided by penalty shots (only matters when draws are not allowed). Defaults on for knockouts."""
        return bool((self.config or {}).get("penalty_shots", self.is_knockout))


class TournamentGroup(UUIDModel):
    """Populated only for group-flavoured stages, including a groups stage
    that later feeds a knockout stage. Not itself club-scoped -- its club is
    reached through ``stage``."""

    stage = models.ForeignKey(TournamentStage, on_delete=models.CASCADE, related_name="groups", verbose_name=_("stage"))
    name = models.CharField(_("name"), max_length=255)
    sequence = models.PositiveSmallIntegerField(_("sequence"), default=0)

    class Meta:
        verbose_name = _("tournament group")
        verbose_name_plural = _("tournament groups")
        ordering = ["stage", "sequence"]

    @property
    def ranked_matches(self):
        """The games this group's ranking is made of: its own, or all of the stage's for a whole-stage placeholder."""
        return self.stage.matches.all() if self.stage.ranks_as_one_group else self.matches.all()

    def __str__(self):
        return f"{self.stage} - {self.name}"


class TournamentRegistration(UUIDModel):
    """A public, no-login application to enter a tournament -- mirrors
    ``registration.models.RegistrationDetails``'s request/decision split
    exactly. Every submission starts pending; only an approval creates the
    live ``TournamentTeam`` (``resulting_tournament_team``). Not itself
    club-scoped -- its club is reached through ``tournament``.

    Team identity is a ``team`` FK *xor* the ``foreign_*`` fields, the same
    "linked entity vs. free-standing data" idiom ``events.EventReferee``
    already uses for ``member``/``external_name``. The host club's own team
    can skip this entirely -- see ``TournamentTeam.registration`` (nullable).
    """

    class Status(models.TextChoices):
        PENDING = "pending", _("pending")
        APPROVED = "approved", _("approved")
        REJECTED = "rejected", _("rejected")

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="registrations", verbose_name=_("tournament"))

    team = models.ForeignKey("teams.Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="tournament_registrations", verbose_name=_("team"))
    foreign_name = models.CharField(_("team name"), max_length=255, blank=True)
    foreign_contact_name = models.CharField(_("contact name"), max_length=255, blank=True)
    foreign_contact_email = models.EmailField(_("contact email"), blank=True)
    foreign_contact_phone = models.CharField(_("contact phone"), max_length=32, blank=True)
    foreign_primary_color = models.CharField(_("primary color"), max_length=7, blank=True)
    foreign_secondary_color = models.CharField(_("secondary color"), max_length=7, blank=True)
    foreign_logo = models.ImageField(_("logo"), upload_to="tournaments/registrations/logos", blank=True)

    status = models.CharField(_("status"), max_length=10, choices=Status.choices, default=Status.PENDING)
    rejection_reason = models.TextField(_("rejection reason"), blank=True)
    status_token = models.CharField(_("status token"), max_length=64, unique=True, default=_generate_status_token, editable=False)
    access_password = models.CharField(_("access password (hashed)"), max_length=128, blank=True, editable=False, help_text=_("Needed next to the private link. Empty: the link alone opens the page (older applications)."))
    auto_created = models.BooleanField(_("made for a team entered by hand"), default=False, editable=False, help_text=_("Made behind the scenes for a team the organisers added (its private page, its chat): nobody applied."))
    messages_seen_at = models.DateTimeField(_("messages seen at"), null=True, blank=True, help_text=_("When the team last opened its messages: newer organiser messages are unread."))
    submitted_at = models.DateTimeField(_("submitted at"), auto_now_add=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("reviewed by"))
    reviewed_at = models.DateTimeField(_("reviewed at"), null=True, blank=True)

    class Meta:
        verbose_name = _("tournament registration")
        verbose_name_plural = _("tournament registrations")
        ordering = ["-submitted_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(team__isnull=False) & Q(foreign_name="")) | (Q(team__isnull=True) & ~Q(foreign_name="")),
                name="tournament_registration_team_xor_foreign_name",
            ),
        ]

    def __str__(self):
        return f"{self.tournament} - {self.display_name}"

    @property
    def display_name(self) -> str:
        return str(self.team) if self.team_id else self.foreign_name

    @property
    def is_foreign(self) -> bool:
        return self.team_id is None


class TournamentRosterRole(models.TextChoices):
    """Shared between ``TournamentRegistrationPlayer`` and
    ``TournamentRosterEntry`` -- one person on a tournament roster is either
    a player or a staff member (coach, physio, ...); a staff row has no
    ``date_of_birth`` (see both models' own ``clean()``) but otherwise shares
    every field a player row has (position, license number, dietary
    restrictions, lunch days)."""

    PLAYER = "player", _("Player")
    STAFF = "staff", _("Staff")


class TournamentRegistrationPlayer(UUIDModel):
    """One roster line submitted with a pending ``TournamentRegistration`` --
    the only place a foreign team's players can be captured before
    approval, since ``TournamentRosterEntry`` (the live roster) requires an
    already-approved ``TournamentTeam`` that doesn't exist yet at submission
    time. Copied into real ``TournamentRosterEntry`` rows by
    ``tournaments.services.registration.approve_registration`` -- kept as a
    separate model rather than letting ``TournamentRosterEntry.tournament_team``
    go nullable, so "submitted, not yet real" and "on the live roster" stay
    two distinct, un-mixable states the same way ``TournamentRegistration``
    and ``TournamentTeam`` themselves do. Meaningless for a club-team
    registration (that roster comes from ``TeamMembership`` at approval
    time instead) -- not enforced by a constraint, since staff may still
    submit a team-linked registration with a proposed line-up here that gets
    replaced by the real roster on approval, and that's a legitimate,
    non-error use. Not itself club-scoped -- its club is reached through
    ``registration``.

    Carries the same extra fields ``TournamentRosterEntry`` does (see that
    model's own docstring for why they're duplicated rather than shared
    through an abstract base -- the two models' name fields don't share a
    shape, a flat first/last name here vs. member-or-foreign-name there) so
    nothing is lost when a foreign team's submitted roster is copied onto
    the live one at approval.
    """

    registration = models.ForeignKey(TournamentRegistration, on_delete=models.CASCADE, related_name="players", verbose_name=_("registration"))
    first_name = models.CharField(_("first name"), max_length=150)
    last_name = models.CharField(_("last name"), max_length=150)
    jersey_number = models.PositiveSmallIntegerField(_("jersey number"), null=True, blank=True)
    role = models.CharField(_("role"), max_length=10, choices=TournamentRosterRole.choices, default=TournamentRosterRole.PLAYER)
    position_label = models.CharField(_("position"), max_length=100, blank=True)
    date_of_birth = models.DateField(_("date of birth"), null=True, blank=True, help_text=_("Players only."))
    license_number = models.CharField(_("license number"), max_length=100, blank=True)
    dietary_restrictions = models.TextField(_("dietary restrictions"), blank=True, help_text=_("Allergies, intolerances, or anything the kitchen should know about."))
    #: List of ISO date strings, a subset of the tournament's own
    #: ``date_range()`` -- meaningless while ``Tournament.lunch_mode`` is
    #: NONE, and (by convention, not a constraint -- see the row form's own
    #: handling) every tournament day when MANDATORY rather than left empty,
    #: so a plain ``len()`` here always gives the right day count either way.
    lunch_days = models.JSONField(_("lunch days"), default=list, blank=True)

    class Meta:
        verbose_name = _("tournament registration player")
        verbose_name_plural = _("tournament registration players")
        ordering = ["registration", "jersey_number"]

    def __str__(self):
        return f"{self.registration} - {self.first_name} {self.last_name}".strip()

    def clean(self):
        if self.role == TournamentRosterRole.STAFF and self.date_of_birth is not None:
            raise ValidationError({"date_of_birth": _("Staff rows don't need a date of birth.")})


class TournamentTeam(UUIDModel):
    """The entity that actually appears on the bracket -- created on
    registration approval (``registration`` set), or directly by tournament
    staff for the host club's own team (``registration`` left null, prefilled
    from the real Team/roster, skipping the public queue by design).

    Team identity is the same ``team`` xor ``foreign_*`` pair as
    ``TournamentRegistration``. ``withdrawn_at`` is a soft state, matching
    ``club.models.Club.archived_at``, not a delete.
    """

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="teams", verbose_name=_("tournament"))
    registration = models.OneToOneField(TournamentRegistration, on_delete=models.SET_NULL, null=True, blank=True, related_name="tournament_team", verbose_name=_("registration"))
    #: The calendar event of a club team's tournament: its line-up decides who is on the roster (see ``sync_team_roster``). The home team's
    #: is the tournament's own ``event``. A guest team has none.
    event = models.OneToOneField("events.Event", on_delete=models.SET_NULL, null=True, blank=True, related_name="tournament_team", verbose_name=_("calendar event"))
    #: A plain public link, not a secret token -- a team's own slate of
    #: matches is public information by design (see the design spec's
    #: public-site section), unlike TournamentRegistration.status_token
    #: which gates contact details. Scoped per-tournament, not per-club (see
    #: this model's own save() override) -- a name collision with a team in
    #: some other tournament shouldn't force an unnecessary "-2" suffix.
    slug = models.SlugField(_("slug"), max_length=255, blank=True)

    team = models.ForeignKey("teams.Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="tournament_entries", verbose_name=_("team"))
    foreign_name = models.CharField(_("team name"), max_length=255, blank=True)
    foreign_contact_name = models.CharField(_("contact name"), max_length=255, blank=True)
    foreign_contact_email = models.EmailField(_("contact email"), blank=True)
    foreign_contact_phone = models.CharField(_("contact phone"), max_length=32, blank=True)
    foreign_primary_color = models.CharField(_("primary color"), max_length=7, blank=True)
    foreign_secondary_color = models.CharField(_("secondary color"), max_length=7, blank=True)
    foreign_logo = models.ImageField(_("logo"), upload_to="tournaments/teams/logos", blank=True)

    #: What a club team is called in this tournament instead of its own name (set for the home team, e.g. to leave out the age group).
    custom_name = models.CharField(_("name in this tournament"), max_length=255, blank=True)

    seed = models.PositiveSmallIntegerField(_("seed"), null=True, blank=True)
    withdrawn_at = models.DateTimeField(_("withdrawn at"), null=True, blank=True)
    #: Shown back to the team on its own status page (TournamentRegistrationStatusView)
    #: as well as to staff -- same "reason travels with the decision" idiom
    #: TournamentRegistration.rejection_reason already uses.
    withdrawal_reason = models.TextField(_("withdrawal reason"), blank=True)

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", _("Unpaid")
        DEPOSIT_RECEIVED = "deposit_received", _("Deposit received")
        FULLY_PAID = "fully_paid", _("Fully paid")

    #: Set by hand from the tournament's own Teams tab -- no invoice/payment
    #: machinery here (see Tournament.deposit_amount's own docstring for
    #: why), just a staff-tracked status against those two reference amounts.
    payment_status = models.CharField(_("payment status"), max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID)
    #: Invoices in the club's finance (shop charges). With them the payment status follows the payments (``tournaments.services.billing``);
    #: without them it is set by hand. ``deposit_order`` is the deposit, ``balance_order`` the rest (entry fee and lunches) once the roster is final.
    deposit_order = models.ForeignKey("shop.Order", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("deposit invoice"))
    balance_order = models.ForeignKey("shop.Order", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("balance invoice"))

    class Meta:
        verbose_name = _("tournament team")
        verbose_name_plural = _("tournament teams")
        ordering = ["tournament", "seed"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(team__isnull=False) & Q(foreign_name="")) | (Q(team__isnull=True) & ~Q(foreign_name="")),
                name="tournament_team_team_xor_foreign_name",
            ),
            models.UniqueConstraint(fields=["tournament", "team"], condition=Q(team__isnull=False), name="unique_real_team_per_tournament"),
            models.UniqueConstraint(fields=["tournament", "slug"], name="unique_tournament_team_slug_per_tournament"),
        ]

    def __str__(self):
        return self.display_name

    def save(self, *args, **kwargs):
        # Deliberately not ClubScopedModel's own slug_source mechanism --
        # that always scopes uniqueness by club, and this needs per-tournament
        # scoping instead (see the slug field's own docstring).
        if not self.slug:
            self.slug = unique_slug(self, self.display_name, scope={"tournament_id": self.tournament_id}, fallback="team")
        super().save(*args, **kwargs)

    @property
    def display_name(self) -> str:
        return (self.custom_name or str(self.team)) if self.team_id else self.foreign_name

    @property
    def display_logo(self):
        """The logo to show for this team -- its own ``foreign_logo`` when
        set (a foreign team, or a club team someone uploaded one for
        anyway), otherwise the club's own crest for a club-linked team (a
        manually-added or home team has no logo of its own to upload --
        it's just the club playing under its own name). Read live off
        the current tenant (``connection.tenant``) rather than copied at creation time, so it stays
        current if the club's crest ever changes. ``None`` when neither
        applies (a foreign team with no logo uploaded)."""
        if self.foreign_logo:
            return self.foreign_logo
        if self.team_id:
            return getattr(connection.tenant, "logo", None) or None
        return None

    @property
    def is_home_team(self) -> bool:
        """Whether this is the tournament's own ``home_team`` -- the one
        entry that can never be withdrawn or deleted (see ``withdraw_team``/
        ``delete_manual_team`` in ``tournaments.services.registration``,
        both of which enforce this same check server-side; this property
        just lets templates ask the same question without duplicating the
        ``team_id``-must-be-set-and-match logic inline)."""
        return self.team_id is not None and self.team_id == self.tournament.home_team_id


class TournamentRosterEntry(UUIDModel):
    """One player on a ``TournamentTeam``'s roster. For a club team, copied
    from ``teams.TeamMembership`` at roster-lock time rather than read live --
    snapshotted, not trailing its source, the same reasoning
    ``club.models.DuesInvoice.amount`` doesn't re-read from its membership
    afterwards -- so a mid-tournament roster edit on the parent team can't
    retroactively change tournament eligibility. A foreign team's players
    have no ``Member``/``User`` at all, just a name. Not itself club-scoped --
    its club is reached through ``tournament_team``.
    """

    tournament_team = models.ForeignKey(TournamentTeam, on_delete=models.CASCADE, related_name="roster_entries", verbose_name=_("tournament team"))
    member = models.ForeignKey("members.Member", on_delete=models.CASCADE, null=True, blank=True, related_name="tournament_roster_entries", verbose_name=_("member"))
    foreign_first_name = models.CharField(_("first name"), max_length=150, blank=True)
    foreign_last_name = models.CharField(_("last name"), max_length=150, blank=True)
    jersey_number = models.PositiveSmallIntegerField(_("jersey number"), null=True, blank=True)
    role = models.CharField(_("role"), max_length=10, choices=TournamentRosterRole.choices, default=TournamentRosterRole.PLAYER)
    position_label = models.CharField(_("position"), max_length=100, blank=True)
    date_of_birth = models.DateField(_("date of birth"), null=True, blank=True, help_text=_("Players only."))
    license_number = models.CharField(_("license number"), max_length=100, blank=True)
    dietary_restrictions = models.TextField(_("dietary restrictions"), blank=True, help_text=_("Allergies, intolerances, or anything the kitchen should know about."))
    #: See ``TournamentRegistrationPlayer.lunch_days`` -- same shape, same
    #: "every tournament day when MANDATORY, not left empty" convention.
    lunch_days = models.JSONField(_("lunch days"), default=list, blank=True)
    #: Lets staff on the roster screen see when a foreign team last touched
    #: its own roster through TournamentRegistrationStatusView's public
    #: edit path -- that write already lands here live, this just makes
    #: *when* visible rather than silent. Also ticks on the home team's own
    #: live-sync writes (tournaments/signals.py) and any staff edit here.
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        verbose_name = _("tournament roster entry")
        verbose_name_plural = _("tournament roster entries")
        ordering = ["tournament_team", "jersey_number"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(member__isnull=False) & Q(foreign_first_name="") & Q(foreign_last_name="")) | (Q(member__isnull=True) & ~Q(foreign_first_name="") & ~Q(foreign_last_name="")),
                name="tournament_roster_entry_member_xor_foreign_name",
            ),
            models.UniqueConstraint(fields=["tournament_team", "jersey_number"], condition=Q(jersey_number__isnull=False), name="unique_jersey_number_per_tournament_team"),
        ]

    def __str__(self):
        return self.display_name

    def clean(self):
        if self.role == TournamentRosterRole.STAFF and self.date_of_birth is not None:
            raise ValidationError({"date_of_birth": _("Staff rows don't need a date of birth.")})

    @property
    def display_name(self) -> str:
        return str(self.member) if self.member_id else f"{self.foreign_first_name} {self.foreign_last_name}".strip()


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= (n % 100) <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


class Match(UUIDModel):
    """One game. Deliberately *not* an ``events.Event`` row -- one Event per
    match would drag in RSVP semantics that don't fit a bracket game and
    could mean dozens of rows per tournament; referee/official assignment
    happens at this level instead (``MatchReferee``/``MatchOfficial``) rather
    than only at the whole-tournament Event. Not itself club-scoped -- its
    club is reached through ``stage``.

    Each side resolves through exactly one of three sources -- direct team,
    winner/loser of another match, or Nth place in a group -- covering round
    robin/groups (direct), single/double-elimination (match-sourced) and
    groups-into-knockout crossover (group-sourced) with one schema. This is a
    three-way choice, more than any existing two-way xor
    ``CheckConstraint`` in this codebase (e.g. ``EventReferee``'s
    member/external_name), so it's enforced in ``clean()`` rather than a
    single airtight DB constraint.
    """

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", _("scheduled")
        IN_PROGRESS = "in_progress", _("in progress")
        COMPLETE = "complete", _("complete")
        CANCELLED = "cancelled", _("cancelled")
        WALKOVER = "walkover", _("walkover")

    stage = models.ForeignKey(TournamentStage, on_delete=models.CASCADE, related_name="matches", verbose_name=_("stage"))
    group = models.ForeignKey(TournamentGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name="matches", verbose_name=_("group"))

    round_number = models.PositiveSmallIntegerField(_("round number"), default=1)
    round_label = models.CharField(_("round label"), max_length=100, blank=True, help_text=_('e.g. "Quarterfinal".'))
    sequence = models.PositiveSmallIntegerField(_("sequence"), default=0, help_text=_("Bracket slot order, for rendering."))

    field = models.ForeignKey(TournamentField, on_delete=models.SET_NULL, null=True, blank=True, related_name="matches", verbose_name=_("field"))
    scheduled_start = models.DateTimeField(_("scheduled start"), null=True, blank=True)
    #: Set by ``allocate_schedule`` on every match it places, cleared by
    #: ``reschedule_match`` on any manual drag/edit -- lets a later
    #: "Generate schedule" run (``allocate_schedule(..., reset=True)``)
    #: replan only what it placed itself, leaving a hand-adjusted placement
    #: alone even though its own ``scheduled_start`` is no longer null.
    auto_scheduled = models.BooleanField(_("auto-scheduled"), default=False, help_text=_("Set by Generate schedule; cleared by any manual reschedule. Lets a later re-run replan only what it placed itself."))
    status = models.CharField(_("status"), max_length=15, choices=Status.choices, default=Status.SCHEDULED)
    referees_required = models.PositiveSmallIntegerField(_("referees needed"), null=True, blank=True, validators=[MaxValueValidator(10)], help_text=_("Only when this game differs from the tournament's referees per game (e.g. a final)."))

    score_home = models.PositiveSmallIntegerField(_("home score"), null=True, blank=True)
    score_away = models.PositiveSmallIntegerField(_("away score"), null=True, blank=True)
    went_to_overtime = models.BooleanField(_("went to overtime"), default=False)
    penalty_home = models.PositiveSmallIntegerField(_("home penalty score"), null=True, blank=True)
    penalty_away = models.PositiveSmallIntegerField(_("away penalty score"), null=True, blank=True)

    home_team = models.ForeignKey(TournamentTeam, on_delete=models.SET_NULL, null=True, blank=True, related_name="home_matches", verbose_name=_("home team"))
    away_team = models.ForeignKey(TournamentTeam, on_delete=models.SET_NULL, null=True, blank=True, related_name="away_matches", verbose_name=_("away team"))
    #: Ice hockey: the goalies in goal when the game started (marked when the game is started on the timeline screen).
    home_goalie = models.ForeignKey("TournamentRosterEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("home goalie"))
    away_goalie = models.ForeignKey("TournamentRosterEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("away goalie"))

    home_source_match = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="feeds_home", verbose_name=_("home source match"))
    home_source_is_winner = models.BooleanField(_("home source is winner"), default=True)
    away_source_match = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="feeds_away", verbose_name=_("away source match"))
    away_source_is_winner = models.BooleanField(_("away source is winner"), default=True)

    home_source_group = models.ForeignKey(TournamentGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name="feeds_home_rank", verbose_name=_("home source group"))
    home_source_rank = models.PositiveSmallIntegerField(_("home source rank"), null=True, blank=True)
    away_source_group = models.ForeignKey(TournamentGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name="feeds_away_rank", verbose_name=_("away source group"))
    away_source_rank = models.PositiveSmallIntegerField(_("away source rank"), null=True, blank=True)

    #: The name a scorekeeper (field link, no account) typed, when they entered the final score. Blank when staff did.
    result_entered_by = models.CharField(_("result entered by"), max_length=80, blank=True, editable=False)

    #: A two-legged tie ("back and forth") is two rows: the bracket match itself is the second leg (later rounds feed from it), and the
    #: first leg points at it. Both carry the same teams/sources; the tie's result is the two scores added together.
    leg_of = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="first_legs", verbose_name=_("first leg of"))

    class Meta:
        verbose_name = _("match")
        verbose_name_plural = _("matches")
        ordering = ["stage", "round_number", "sequence"]

    #: A game that settles the final ranking: its winner takes this place and its loser the next one. Set by hand on custom-stage games.
    decides_place = models.PositiveSmallIntegerField(_("decides place"), null=True, blank=True)

    def __str__(self):
        return f"{self.home_display} vs {self.away_display}"

    @property
    def draw_allowed(self) -> bool:
        """Whether this game may end level: a game that decides a place never can, whatever its stage allows."""
        return self.decides_place is None and self.stage.allows_draws

    @property
    def uses_penalty_shots(self) -> bool:
        """A level game of a stage that allows draws is still settled by shots when a place hangs on it."""
        return self.stage.uses_penalty_shots or (self.decides_place is not None and self.stage.allows_draws)

    def clean(self):
        self._clean_side("home", self.home_team_id, self.home_source_match_id, self.home_source_group_id)
        self._clean_side("away", self.away_team_id, self.away_source_match_id, self.away_source_group_id)

    def _clean_side(self, label, team_id, source_match_id, source_group_id):
        configured = [value is not None for value in (team_id, source_match_id, source_group_id)]
        if sum(configured) > 1:
            raise ValidationError({f"{label}_team": _("Only one of a direct team, a source match, or a source group may be set.")})

    @property
    def home_display(self) -> str:
        return self._side_display("home")

    @property
    def away_display(self) -> str:
        return self._side_display("away")

    def _side_display(self, label: str) -> str:
        """What to show for a side that isn't a plain, already-known team --
        "Winner/Loser of [that match's own round]" for a bracket slot
        sourced from another match (see ``home_source_match``/
        ``away_source_match``), or "Nth of [group]" for one sourced from a
        group's own standings (``home_source_group``/``away_source_group``,
        filled in later by ``resolve_match_slots``) -- so an unplayed
        knockout slot reads as an actual bracket position instead of a bare,
        undifferentiated "TBD"."""
        if getattr(self, f"{label}_team_id"):
            return str(getattr(self, f"{label}_team"))
        if getattr(self, f"{label}_source_match_id"):
            source_match = getattr(self, f"{label}_source_match")
            is_winner = getattr(self, f"{label}_source_is_winner")
            return source_match._winner_or_loser_label(is_winner)
        if getattr(self, f"{label}_source_group_id"):
            source_group = getattr(self, f"{label}_source_group")
            rank = getattr(self, f"{label}_source_rank")
            rank_label = _ordinal(rank) if rank else "?"
            return str(_("%(rank)s of %(group)s") % {"rank": rank_label, "group": source_group.name})
        return str(_("TBD"))

    def _winner_or_loser_label(self, is_winner: bool) -> str:
        label = self.round_label or str(_("Match %(n)s") % {"n": self.sequence + 1})
        has_siblings = type(self).objects.filter(stage_id=self.stage_id, round_number=self.round_number, round_label=self.round_label).count() > 1
        if has_siblings:
            label = f"{label} {self.sequence + 1}"
        template = _("Winner of %(match)s") if is_winner else _("Loser of %(match)s")
        return str(template % {"match": label})

    @property
    def first_leg(self):
        """The first leg of this (second-leg) tie, else ``None``."""
        if self.leg_of_id is not None:
            return None
        cached = self.__dict__.get("_first_leg_cache", False)  # set for a whole list at once by the API
        return cached if cached is not False else next(iter(self.first_legs.all()), None)

    @property
    def leg_number(self) -> int | None:
        if self.leg_of_id is not None:
            return 1
        return 2 if self.first_leg is not None else None

    @property
    def aggregate(self) -> tuple[int, int] | None:
        """Home/away goals of the whole tie (both legs added up), for a second leg whose first leg has been played; else ``None``."""
        first = self.first_leg
        if first is None or first.score_home is None or first.score_away is None or self.score_home is None or self.score_away is None:
            return None
        return first.score_home + self.score_home, first.score_away + self.score_away

    @property
    def winner(self):
        if self.leg_of_id is not None:
            return None  # a first leg never decides a tie by itself
        if self.first_leg is not None:
            total = self.aggregate
            if total is None:
                return None
            if total[0] != total[1]:
                return self.home_team if total[0] > total[1] else self.away_team
            if self.penalty_home is not None and self.penalty_away is not None and self.penalty_home != self.penalty_away:
                return self.home_team if self.penalty_home > self.penalty_away else self.away_team
            return None
        if self.score_home is None or self.score_away is None:
            return None
        if self.score_home > self.score_away:
            return self.home_team
        if self.score_away > self.score_home:
            return self.away_team
        if self.penalty_home is not None and self.penalty_away is not None and self.penalty_home != self.penalty_away:
            return self.home_team if self.penalty_home > self.penalty_away else self.away_team  # level after play: the shootout decides
        return None  # a draw has no winner/loser to feed forward

    @property
    def loser(self):
        if self.winner is None:
            return None
        return self.away_team if self.winner == self.home_team else self.home_team


class ScheduleBlock(UUIDModel):
    """A reserved window on the schedule that isn't a match -- lunch, an
    opening ceremony, anything staff want auto-generation to route around
    rather than have to eyeball and manually work between. Not itself
    club-scoped -- its club is reached through ``tournament``.

    ``field`` and ``teams`` are deliberately independent knobs, not one
    "applies to everything" flag: ``field`` blank reserves no field, only
    the selected team(s)' own clock (a team-wide break that doesn't care
    which pitch is free); ``teams`` empty reserves the field only, with no
    team's clock affected. Respected by
    ``tournaments.services.scheduling.allocate_schedule`` -- a block is
    treated the same way an already-placed match's own clock is, pushing a
    candidate start past it, not merely shown for staff to plan around by
    eye."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="schedule_blocks", verbose_name=_("tournament"))
    title = models.CharField(_("title"), max_length=255, help_text=_('e.g. "Lunch break", "Opening ceremony".'))
    starts_at = models.DateTimeField(_("starts at"))
    ends_at = models.DateTimeField(_("ends at"))
    field = models.ForeignKey(TournamentField, on_delete=models.CASCADE, null=True, blank=True, related_name="schedule_blocks", verbose_name=_("field"), help_text=_("Leave blank to reserve this time for the selected team(s) only, on every field."))
    teams = models.ManyToManyField(TournamentTeam, blank=True, related_name="schedule_blocks", verbose_name=_("teams"), help_text=_("Leave blank to reserve the field only -- no team's own clock is affected."))

    class Kind(models.TextChoices):
        BLOCK = "block", _("Block")
        LUNCH = "lunch", _("Lunch")

    #: ``lunch`` blocks are generated by ``tournaments.services.lunch_schedule`` (one per sitting) and are the only ones it deletes or
    #: regenerates; ``block`` ones are manual. For a lunch block ``starts_at``/``ends_at`` span the *padded* window (the sitting plus the
    #: gap before and after, so the scheduler keeps the teams' games out of it) while ``lunch_start``/``lunch_end`` hold the real sitting.
    location = models.CharField(_("location"), max_length=255, blank=True, help_text=_("Where it takes place, if that is not (only) the field: a field name or any text, e.g. \"Main hall\"."))
    kind = models.CharField(_("kind"), max_length=10, choices=Kind.choices, default=Kind.BLOCK)
    lunch_start = models.DateTimeField(_("lunch starts"), null=True, blank=True, help_text=_("Lunch blocks only: when the sitting really starts (the block itself includes the padding)."))
    lunch_end = models.DateTimeField(_("lunch ends"), null=True, blank=True)
    #: Planning only: the scheduler still keeps the time free, but it is left off everything teams and visitors see.
    is_private = models.BooleanField(_("private"), default=False, help_text=_("Only visible on the tournament's management pages, not on the tournament or team timelines."))

    class Meta:
        verbose_name = _("schedule block")
        verbose_name_plural = _("schedule blocks")
        ordering = ["tournament", "starts_at"]

    def __str__(self):
        return f"{self.tournament} - {self.title}"

    def clean(self):
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": _("Must be after the start time.")})


class TournamentReferee(UUIDModel):
    """One person in a tournament's pool of referees: a club member or an outside referee (by name), with the time they are off. The
    planning (``tournaments.services.referees``) only picks referees from this pool. Not itself club-scoped -- its club is reached through
    ``tournament``."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="referee_pool", verbose_name=_("tournament"))
    member = models.ForeignKey("members.Member", on_delete=models.CASCADE, null=True, blank=True, related_name="tournament_referee_pools", verbose_name=_("member"))
    external_name = models.CharField(_("external referee name"), max_length=255, blank=True)
    #: ``[{"date": "2026-09-19", "start": "12:00", "end": "14:00"}, ...]``: no game is planned that overlaps one of these.
    unavailable = models.JSONField(_("time off"), default=list, blank=True)
    max_games_per_day = models.PositiveSmallIntegerField(_("most games per day"), null=True, blank=True, help_text=_("Leave blank for no limit."))
    fee = models.DecimalField(_("own fee"), max_digits=6, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)], help_text=_("Empty: the tournament's referee fee."))
    note = models.CharField(_("note"), max_length=255, blank=True, help_text=_("Printed on the referee's own planning, e.g. a phone number."))

    class Meta:
        verbose_name = _("tournament referee")
        verbose_name_plural = _("tournament referees")
        ordering = ["tournament", "created"]
        constraints = [
            models.UniqueConstraint(fields=["tournament", "member"], condition=Q(member__isnull=False), name="unique_member_per_referee_pool"),
            models.CheckConstraint(
                condition=(Q(member__isnull=False) & Q(external_name="")) | (Q(member__isnull=True) & ~Q(external_name="")),
                name="tournament_referee_member_xor_external_name",
            ),
        ]

    def __str__(self):
        return self.display_name

    @property
    def display_name(self) -> str:
        return str(self.member) if self.member_id else self.external_name


class MatchReferee(UUIDModel):
    """One referee assigned to one match -- per-game, not per-tournament, since
    a home tournament typically rotates referees match by match rather than
    fielding one referee for the whole event. Mirrors ``events.EventReferee``'s
    member/external xor exactly. Not itself club-scoped -- its club is
    reached through ``match``."""

    class Status(models.TextChoices):
        INVITED = "invited", _("invited")
        CONFIRMED = "confirmed", _("confirmed")

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="referees", verbose_name=_("match"))
    #: The pool entry this assignment was planned from; ``member``/``external_name`` repeat who that is.
    referee = models.ForeignKey(TournamentReferee, on_delete=models.CASCADE, null=True, blank=True, related_name="assignments", verbose_name=_("pool referee"))
    #: Set by the planning; a hand-picked assignment has it off and survives planning again.
    auto_assigned = models.BooleanField(_("auto-assigned"), default=False)
    member = models.ForeignKey("members.Member", on_delete=models.CASCADE, null=True, blank=True, related_name="tournament_referee_assignments", verbose_name=_("member"))
    external_name = models.CharField(_("external referee name"), max_length=255, blank=True)
    status = models.CharField(_("status"), max_length=10, choices=Status.choices, default=Status.CONFIRMED)
    assigned_by = models.ForeignKey("members.Member", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("assigned by"))

    class Meta:
        verbose_name = _("match referee")
        verbose_name_plural = _("match referees")
        ordering = ["match"]
        constraints = [
            models.UniqueConstraint(fields=["match", "member"], condition=Q(member__isnull=False), name="unique_referee_per_match"),
            models.UniqueConstraint(fields=["match", "referee"], condition=Q(referee__isnull=False), name="unique_pool_referee_per_match"),
            models.CheckConstraint(
                condition=(Q(member__isnull=False) & Q(external_name="")) | (Q(member__isnull=True) & ~Q(external_name="")),
                name="match_referee_member_xor_external_name",
            ),
        ]

    def __str__(self):
        return f"{self.match} - {self.display_name}"

    @property
    def display_name(self) -> str:
        if self.referee_id:
            return self.referee.display_name  # the pool entry knows the current name
        return str(self.member) if self.member_id else self.external_name


class MatchOfficial(UUIDModel):
    """An off-ice/off-field role for one match (scorekeeper, timekeeper, ...) --
    same shape as ``MatchReferee``, mirroring ``events.EventOfficial`` the same
    way ``MatchReferee`` mirrors ``events.EventReferee``. Not itself
    club-scoped -- its club is reached through ``match``."""

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="officials", verbose_name=_("match"))
    member = models.ForeignKey("members.Member", on_delete=models.CASCADE, null=True, blank=True, related_name="tournament_official_assignments", verbose_name=_("member"))
    external_name = models.CharField(_("external official name"), max_length=255, blank=True)
    role_label = models.CharField(_("role"), max_length=100, blank=True, help_text=_('e.g. "Scorekeeper", "Timekeeper".'))
    assigned_by = models.ForeignKey("members.Member", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("assigned by"))

    class Meta:
        verbose_name = _("match official")
        verbose_name_plural = _("match officials")
        ordering = ["match"]
        constraints = [
            models.UniqueConstraint(fields=["match", "member"], condition=Q(member__isnull=False), name="unique_official_per_match"),
            models.CheckConstraint(
                condition=(Q(member__isnull=False) & Q(external_name="")) | (Q(member__isnull=True) & ~Q(external_name="")),
                name="match_official_member_xor_external_name",
            ),
        ]

    def __str__(self):
        return f"{self.match} - {self.display_name}"

    @property
    def display_name(self) -> str:
        return str(self.member) if self.member_id else self.external_name


class DressingRoom(UUIDModel):
    """A club's physical room -- persists across tournaments and seasons, not
    owned by one tournament, same reasoning ``events.Location`` is a
    permanent club record rather than a per-event one."""

    name = models.CharField(_("name"), max_length=255)
    capacity = models.PositiveSmallIntegerField(_("capacity"), null=True, blank=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("dressing room")
        verbose_name_plural = _("dressing rooms")
        ordering = ["name"]

    def __str__(self):
        return self.name


class DressingRoomAssignment(UUIDModel):
    """One team's booking of one dressing room, for part or all of a
    tournament. Double-booking is checked in a service (a capacity-style
    select-for-update lock, the same shape already used for referee
    assignment) rather than a DB constraint, since two overlapping bookings
    of the *same room* for the *same team* are the only thing a UniqueConstraint
    can cheaply express -- true overlap-across-teams needs a query. Not
    itself club-scoped -- its club is reached through ``dressing_room``."""

    dressing_room = models.ForeignKey(DressingRoom, on_delete=models.CASCADE, related_name="assignments", verbose_name=_("dressing room"))
    tournament_team = models.ForeignKey(TournamentTeam, on_delete=models.CASCADE, related_name="dressing_room_assignments", verbose_name=_("tournament team"))
    assigned_from = models.DateTimeField(_("assigned from"), null=True, blank=True)
    assigned_until = models.DateTimeField(_("assigned until"), null=True, blank=True)
    note = models.TextField(_("note"), blank=True)

    class Meta:
        verbose_name = _("dressing room assignment")
        verbose_name_plural = _("dressing room assignments")
        ordering = ["dressing_room", "assigned_from"]
        constraints = [
            models.UniqueConstraint(fields=["dressing_room", "tournament_team"], name="unique_dressing_room_assignment"),
        ]

    def __str__(self):
        return f"{self.dressing_room} - {self.tournament_team}"


class TournamentTask(UUIDModel):
    """A volunteer shift ("Gate duty, Field 2, 09:00-10:30") -- the tournament
    counterpart to ``events.EventTask``'s one-off logistics ask ("bring fruit
    for half-time"), extended with the time and place a shift needs that a
    single-event favour doesn't. Coverage/claim display (family label, not
    the claiming member's own name) and the capacity-locked claim itself
    mirror ``events.EventTask``/``events.services.tasks.claim_task`` exactly
    -- see ``tournaments.services.tasks``. ``is_full``/``claim_labels`` are
    computed by the view layer at render time, same as EventTask's own
    context annotations, not model properties. Not itself club-scoped -- its
    club is reached through ``tournament``."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="tasks", verbose_name=_("tournament"))
    title = models.CharField(_("title"), max_length=255)
    description = models.TextField(_("description"), blank=True)
    starts_at = models.DateTimeField(_("starts at"))
    ends_at = models.DateTimeField(_("ends at"))
    location_label = models.CharField(_("location"), max_length=255, blank=True, help_text=_('e.g. "Entrance", "Kiosk", "Scoreboard — Field 2".'))
    needed_quantity = models.PositiveSmallIntegerField(_("needed quantity"), default=1, help_text=_("How many people need to cover this shift."))
    created_by = models.ForeignKey("members.Member", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("created by"))
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        verbose_name = _("tournament task")
        verbose_name_plural = _("tournament tasks")
        ordering = ["tournament", "starts_at"]

    def __str__(self):
        return f"{self.tournament} - {self.title}"

    def clean(self):
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": _("Must be after the start time.")})


class TournamentTaskClaim(UUIDModel):
    """One person's claim on one slot of a ``TournamentTask`` -- a straight
    mirror of ``events.EventTaskClaim``, capacity-checked the identical way
    (see ``tournaments.services.tasks.claim_task``)."""

    task = models.ForeignKey(TournamentTask, on_delete=models.CASCADE, related_name="claims", verbose_name=_("task"))
    member = models.ForeignKey("members.Member", on_delete=models.CASCADE, related_name="tournament_task_claims", verbose_name=_("member"))
    claimed_at = models.DateTimeField(_("claimed at"), auto_now_add=True)

    class Meta:
        verbose_name = _("tournament task claim")
        verbose_name_plural = _("tournament task claims")
        ordering = ["task", "claimed_at"]
        constraints = [
            models.UniqueConstraint(fields=["task", "member"], name="unique_claim_per_member_per_tournament_task"),
        ]

    def __str__(self):
        return f"{self.task} - {self.member}"


class MatchEventType(models.TextChoices):
    GOAL = "goal", _("goal")
    PENALTY = "penalty", _("penalty")
    GOALIE_CHANGE = "goalie_change", _("goalie change")
    TIMEOUT = "timeout", _("timeout")
    OTHER = "other", _("other")


class MatchAttribute(UUIDModel):
    """A per-match number a tournament tracks for every game besides the score (shots, penalty minutes ...), defined once per tournament.
    ``manual`` attributes are entered with the result; ``timeline`` ones are derived from the match timeline (``MatchEvent``): the number
    of events of ``event_type`` per side (``count``) or the sum of their ``value`` (``sum``). Standings can use the per-team totals as a
    tie-breaker (``attr:<key>``). Not itself club-scoped -- its club is reached through ``tournament``."""

    class Source(models.TextChoices):
        MANUAL = "manual", _("manual")
        TIMELINE = "timeline", _("timeline")

    class Aggregate(models.TextChoices):
        COUNT = "count", _("count")
        SUM = "sum", _("sum")

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="match_attributes", verbose_name=_("tournament"))
    name = models.CharField(_("name"), max_length=100)
    key = models.SlugField(_("key"), max_length=50, allow_unicode=False)
    source = models.CharField(_("source"), max_length=10, choices=Source.choices, default=Source.MANUAL)
    event_type = models.CharField(_("event type"), max_length=20, choices=MatchEventType.choices, blank=True)
    aggregate = models.CharField(_("aggregate"), max_length=5, choices=Aggregate.choices, blank=True)
    position = models.PositiveSmallIntegerField(_("position"), default=0)

    class Meta:
        verbose_name = _("match attribute")
        verbose_name_plural = _("match attributes")
        ordering = ["tournament", "position", "created"]
        constraints = [models.UniqueConstraint(fields=["tournament", "key"], name="unique_match_attribute_key_per_tournament")]

    def __str__(self):
        return self.name


class MatchAttributeValue(UUIDModel):
    """One match's value of one attribute, per side. Manual ones are entered with the result, timeline ones are recomputed from the events."""

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="attribute_values", verbose_name=_("match"))
    attribute = models.ForeignKey(MatchAttribute, on_delete=models.CASCADE, related_name="values", verbose_name=_("attribute"))
    home_value = models.PositiveIntegerField(_("home value"), default=0)
    away_value = models.PositiveIntegerField(_("away value"), default=0)

    class Meta:
        verbose_name = _("match attribute value")
        verbose_name_plural = _("match attribute values")
        constraints = [models.UniqueConstraint(fields=["match", "attribute"], name="unique_attribute_value_per_match")]

    def __str__(self):
        return f"{self.attribute}: {self.home_value}-{self.away_value}"


class MatchEvent(UUIDModel):
    """One entry of a match's timeline (a goal, a penalty ...). Goal events fill in the match score and the timeline attributes are
    recomputed from them (``tournaments.services.timeline``). ``side`` is null for a neutral event (a period end). Not itself
    club-scoped -- its club is reached through ``match``."""

    class Side(models.TextChoices):
        HOME = "home", _("home")
        AWAY = "away", _("away")

    Type = MatchEventType

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="events", verbose_name=_("match"))
    type = models.CharField(_("type"), max_length=20, choices=MatchEventType.choices)
    side = models.CharField(_("side"), max_length=4, choices=Side.choices, blank=True, help_text=_("Empty for a neutral event, e.g. the end of a period."))
    minute = models.PositiveSmallIntegerField(_("minute"), null=True, blank=True)
    second = models.PositiveSmallIntegerField(_("second"), null=True, blank=True, help_text=_("0-59, within the minute."))
    player = models.CharField(_("player"), max_length=100, blank=True)
    player_entry = models.ForeignKey("TournamentRosterEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name=_("player entry"), help_text=_("The roster player of the team, when picked from the roster."))
    details = models.JSONField(_("details"), default=dict, blank=True, help_text=_("Assists, penalty code and length, goalie in/out ... as picked on the game screen (names are copied, so history survives a roster change)."))
    note = models.CharField(_("note"), max_length=255, blank=True)
    value = models.IntegerField(_("value"), null=True, blank=True, help_text=_("A number that belongs to the event, e.g. penalty minutes."))

    class Meta:
        verbose_name = _("match event")
        verbose_name_plural = _("match events")
        ordering = [models.F("minute").asc(nulls_last=True), models.F("second").asc(nulls_last=True), "created"]

    def __str__(self):
        return f"{self.type} ({self.side or '-'}) {self.match_id}"


class TournamentFollower(UUIDModel):
    """A visitor's browser that follows teams of a tournament for push alerts (no account: the push subscription is the identity).
    ``prefs`` holds which alerts it wants: ``pre_game``, ``start``, ``goals``, ``penalties``, ``end`` and ``blocks`` (booleans)."""

    PREFS = ("pre_game", "start", "goals", "penalties", "end", "blocks")

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="followers", verbose_name=_("tournament"))
    teams = models.ManyToManyField("TournamentTeam", blank=True, related_name="followers", verbose_name=_("followed teams"))
    endpoint = models.TextField(_("endpoint"))
    p256dh = models.CharField(_("p256dh key"), max_length=255)
    auth = models.CharField(_("auth secret"), max_length=255)
    prefs = models.JSONField(_("alerts"), default=dict, blank=True)
    lang = models.CharField(_("language"), max_length=5, default="en")
    last_seen = models.DateTimeField(_("last seen"), auto_now=True)

    class Meta:
        verbose_name = _("tournament follower")
        verbose_name_plural = _("tournament followers")
        constraints = [models.UniqueConstraint(fields=["tournament", "endpoint"], name="tournaments_follower_unique_endpoint")]

    def __str__(self):
        return f"follower {self.endpoint[:30]} of {self.tournament_id}"

    def wants(self, kind: str) -> bool:
        return bool(self.prefs.get(kind, True))


class TournamentAlertLog(UUIDModel):
    """Which timed alerts (a game or block about to start) have been sent already, so a minute-by-minute job never repeats one."""

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="alert_log", verbose_name=_("tournament"))
    kind = models.CharField(_("kind"), max_length=20)
    key = models.CharField(_("key"), max_length=64, help_text=_("The id of the match or block the alert was about."))

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tournament", "kind", "key"], name="tournaments_alertlog_unique")]


class TournamentMessage(UUIDModel):
    """One message between the organisers and a team's responsible person. ``registration`` is the team's application (its private
    link is how the team gets in); empty means a broadcast to every team. The team side has no account, so ``author`` is a name."""

    class Sender(models.TextChoices):
        ORGANISER = "organiser", _("organiser")
        TEAM = "team", _("team")

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name="messages", verbose_name=_("tournament"))
    registration = models.ForeignKey("TournamentRegistration", on_delete=models.CASCADE, null=True, blank=True, related_name="messages", verbose_name=_("registration"))
    sender = models.CharField(_("sender"), max_length=10, choices=Sender.choices)
    author = models.CharField(_("author"), max_length=150, blank=True)
    body = models.TextField(_("message"), max_length=4000)
    read_by_organisers = models.BooleanField(_("read by the organisers"), default=False)

    class Meta:
        verbose_name = _("tournament message")
        verbose_name_plural = _("tournament messages")
        ordering = ["created"]
        indexes = [models.Index(fields=["tournament", "registration", "created"])]

    def __str__(self):
        return f"{self.sender} message in {self.tournament_id}"
