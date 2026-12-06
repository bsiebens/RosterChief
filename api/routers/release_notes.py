"""Release notes from the platform team (``/api/v1/release-notes``): the pop-up in the management app.
Written in the control panel; here a signed-in admin or staff member only reads the ones they have not closed, and closes them."""

import uuid

from django_tenants.utils import get_public_schema_name
from ninja import Router, Schema
from pydantic import Field

from controlpanel.services import release_notes

router = Router()


class ReleaseNoteOut(Schema):
    id: uuid.UUID
    version: str
    title: str
    body_html: str
    published_at: str


class DismissIn(Schema):
    ids: list[uuid.UUID] = Field(max_length=50)


@router.get("", response=list[ReleaseNoteOut], summary="Release notes I have not closed yet, newest first", operation_id="list_release_notes")
def list_unseen(request):
    if request.tenant.schema_name == get_public_schema_name():
        return []  # the club picker has no pop-up
    return [{"id": n.pk, "version": n.version, "title": n.title, "body_html": release_notes.render_html(n.body), "published_at": n.published_at.isoformat()} for n in release_notes.unseen_for(request.user)]


@router.post("/dismiss", response={204: None}, summary="Close release notes: they do not pop up again", operation_id="dismiss_release_notes")
def dismiss(request, payload: DismissIn):
    release_notes.dismiss(request.user, payload.ids)
    return 204, None
