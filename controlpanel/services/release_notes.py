"""Release notes: Markdown rendering and who still has to see which note."""

import datetime

from django.db.models import Exists, OuterRef
from django.utils import timezone

from controlpanel.models import ReleaseNote, ReleaseNoteDismissal

#: A note only pops up for this long after publishing. Accounts have no join date to compare with, so without a limit a newly
#: invited admin would be shown every note ever written. Dismissing is per user; this only stops very old notes from appearing.
POPUP_DAYS = 60


def render_html(body: str) -> str:
    """Markdown -> sanitized HTML (the same renderer and allow-list as club news)."""
    from news.services import render_body_html

    return render_body_html(body)


def unseen_for(user, now=None):
    """Published notes this user has not closed yet, still inside the pop-up window, newest first."""
    now = now or timezone.now()
    dismissed = ReleaseNoteDismissal.objects.filter(note=OuterRef("pk"), user=user)
    return ReleaseNote.objects.filter(published_at__isnull=False, published_at__lte=now, published_at__gte=now - datetime.timedelta(days=POPUP_DAYS)).exclude(Exists(dismissed)).order_by("-published_at")


def dismiss(user, note_ids) -> int:
    """Marks the given published notes as seen by ``user``. Unknown or draft ids are ignored. Returns how many were new."""
    notes = ReleaseNote.objects.filter(pk__in=list(note_ids), published_at__isnull=False).exclude(dismissals__user=user)
    # ignore_conflicts covers two tabs closing the same note at once
    return len(ReleaseNoteDismissal.objects.bulk_create([ReleaseNoteDismissal(note=n, user=user) for n in notes], ignore_conflicts=True))


def publish(note: ReleaseNote, now=None) -> ReleaseNote:
    if note.published_at is None:
        note.published_at = now or timezone.now()
        note.save(update_fields=["published_at", "modified"])
    return note
