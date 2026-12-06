"""Release notes for club admins and staff: written here in Markdown, shown once in a pop-up in the management app."""

from uuid import UUID

from django.shortcuts import get_object_or_404
from ninja import Router, Schema
from pydantic import Field

from controlpanel import audit
from controlpanel.models import ReleaseNote
from controlpanel.services import release_notes as svc

from ..auth import superuser_auth
from ..errors import ApiError

router = Router(tags=["release notes"], auth=superuser_auth)


class ReleaseNoteIn(Schema):
    version: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    publish: bool = False


class ReleaseNoteOut(Schema):
    id: UUID
    version: str
    title: str
    body: str
    body_html: str
    published_at: str | None
    created: str
    seen_count: int


class PreviewIn(Schema):
    body: str = Field(max_length=20000)


class PreviewOut(Schema):
    html: str


def _out(note: ReleaseNote) -> dict:
    return {
        "id": note.pk,
        "version": note.version,
        "title": note.title,
        "body": note.body,
        "body_html": svc.render_html(note.body),
        "published_at": note.published_at.isoformat() if note.published_at else None,
        "created": note.created.isoformat(),
        "seen_count": note.dismissals.count(),
    }


def _clean(payload: ReleaseNoteIn) -> dict:
    values = {"version": payload.version.strip(), "title": payload.title.strip(), "body": payload.body.strip()}
    empty = {key: "Required." for key, value in values.items() if not value}
    if empty:
        raise ApiError(422, "validation_error", "Fill in the version, title and text.", fields=empty)
    return values


@router.get("/release-notes", response=list[ReleaseNoteOut], summary="All release notes, drafts first, then newest published")
def list_notes(request):
    notes = list(ReleaseNote.objects.all())
    notes.sort(key=lambda n: (n.published_at is not None, -(n.published_at or n.created).timestamp()))
    return [_out(n) for n in notes]


@router.post("/release-notes/preview", response=PreviewOut, summary="Render Markdown the way the pop-up will")
def preview(request, payload: PreviewIn):
    return {"html": svc.render_html(payload.body)}


@router.post("/release-notes", response={201: ReleaseNoteOut}, summary="Write a release note (a draft, or published at once)")
def create_note(request, payload: ReleaseNoteIn):
    note = ReleaseNote.objects.create(created_by=request.user, **_clean(payload))
    if payload.publish:
        svc.publish(note)
    audit.record(request.user, "release_note.published" if payload.publish else "release_note.created", target=note, data={"version": note.version})
    return 201, _out(note)


@router.put("/release-notes/{note_id}", response=ReleaseNoteOut, summary="Edit a release note (fixing a published one does not show it again)")
def update_note(request, note_id: UUID, payload: ReleaseNoteIn):
    note = get_object_or_404(ReleaseNote, pk=note_id)
    for key, value in _clean(payload).items():
        setattr(note, key, value)
    note.save()
    if payload.publish:
        svc.publish(note)
    audit.record(request.user, "release_note.updated", target=note, data={"version": note.version})
    return _out(note)


@router.post("/release-notes/{note_id}/publish", response=ReleaseNoteOut, summary="Publish a draft: admins and staff see it at their next visit")
def publish_note(request, note_id: UUID):
    note = svc.publish(get_object_or_404(ReleaseNote, pk=note_id))
    audit.record(request.user, "release_note.published", target=note, data={"version": note.version})
    return _out(note)


@router.post("/release-notes/{note_id}/unpublish", response=ReleaseNoteOut, summary="Take a note back to draft: nobody sees it any more (those who closed it keep that)")
def unpublish_note(request, note_id: UUID):
    note = get_object_or_404(ReleaseNote, pk=note_id)
    note.published_at = None
    note.save(update_fields=["published_at", "modified"])
    audit.record(request.user, "release_note.unpublished", target=note, data={"version": note.version})
    return _out(note)


@router.delete("/release-notes/{note_id}", response={204: None}, summary="Delete a release note")
def delete_note(request, note_id: UUID):
    note = get_object_or_404(ReleaseNote, pk=note_id)
    audit.record(request.user, "release_note.deleted", target=note, data={"version": note.version, "title": note.title})
    note.delete()
    return 204, None
