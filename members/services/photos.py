"""Who may see a member's picture. Pictures live in private storage (``rosterchief.storage``) and are only ever
streamed by ``members.views.MemberPhotoView`` after this check; there is no public URL for them.

* ``profile_photo``, the self-service picture the apps show: the member themselves, and anyone who is a user of the
  club the request is for. Never public.
* ``player_photo``, the official picture: anyone once ``photo_public_consent`` is set (the public roster); otherwise the
  member themselves, and on a club's own host whoever may manage members (``members.manage_members``), plus the
  platform owner for support.
* no ``field``: the *effective* picture, the profile picture, else the player picture. The player picture used as that
  fallback is shown club-wide like a profile picture (otherwise rosters would show broken images); asked for directly
  it keeps the stricter rules.
* ``staff_photo``, the picture used for staff positions: the same rules as ``player_photo``.
* the *position* pictures the club apps show: ``roster`` (a player position: the player picture, else the profile
  picture) and ``staff_roster`` (a staff position: the staff picture, else the player picture, else the profile
  picture). Shown club-wide like a profile picture; a player or staff picture also to anyone once
  ``photo_public_consent`` is set, a profile picture never. The public roster API does not use these.

Parents and guardians (families) do exist now (``members.models.FamilyMembership``) but do not grant picture access
yet; if that is wanted, the check belongs next to the "member themselves" checks below.
"""

from django.core.exceptions import ObjectDoesNotExist

from members.models import Member
from members.services import access
from members.services.access import MANAGE_MEMBERS  # noqa: F401  (re-exported)


def is_member_themselves(user, member: Member) -> bool:
    return member.user_id is not None and member.user_id == user.pk


def is_user_of_club(user, club) -> bool:
    """A signed-in user with a permissions row in ``club`` (checked in the club's schema, which the request has active)."""
    if club is None:
        return False
    try:
        return user.tenant_perms is not None
    except ObjectDoesNotExist:
        return False


def can_manage_members(user, club) -> bool:
    return club is not None and access.can_manage_members(user)


def picture_for(member: Member, field: str | None):
    """The stored file behind ``field`` (see ``can_view_member_photo``); empty or ``None`` when there is none."""
    if field is None:
        return member.photo
    if field == "roster":
        return member.roster_picture
    if field == "staff_roster":
        return member.staff_roster_picture
    return getattr(member, field)


def can_view_member_photo(user, member: Member, club=None, field: str | None = None) -> bool:
    """``field`` is ``"player_photo"``, ``"profile_photo"``, ``"staff_photo"``, ``"roster"``, ``"staff_roster"`` or ``None``
    for the effective picture."""
    authenticated = user is not None and user.is_authenticated and user.is_active
    if field is None:
        if member.profile_photo:
            field = "profile_photo"
        elif member.player_photo and can_view_member_photo(user, member, club, field="profile_photo"):
            return True
        else:
            field = "player_photo"
    if field in ("roster", "staff_roster"):
        chosen = picture_for(member, field)
        publishable = bool(chosen) and chosen.name != member.profile_photo.name
        return (publishable and member.photo_public_consent) or can_view_member_photo(user, member, club, field="profile_photo")
    if field == "profile_photo":
        if not authenticated:
            return False
        return is_member_themselves(user, member) or is_user_of_club(user, club) or can_manage_members(user, club)
    if member.photo_public_consent:
        return True
    if not authenticated:
        return False
    return is_member_themselves(user, member) or can_manage_members(user, club)
