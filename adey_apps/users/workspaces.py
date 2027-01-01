import re

from allauth.socialaccount.models import SocialAccount
from django.core.exceptions import ValidationError
from rest_framework.exceptions import PermissionDenied

from adey_apps.users.models import User, Workspace, WorkspaceMember


def get_membership(user: User, identifier: str | None = None) -> WorkspaceMember:
    """The user's membership of the named workspace, or of their oldest one if none is named."""
    memberships = WorkspaceMember.objects.filter(user=user).select_related("workspace").order_by("id")
    try:
        if identifier:
            memberships = memberships.filter(workspace__identifier=identifier)
        membership = memberships.first()
    except ValidationError:  # not a UUID
        membership = None
    if membership is None:
        raise PermissionDenied("You don't have access to this workspace.")
    return membership


def request_workspace(request) -> Workspace:
    return get_membership(request.user, request.headers.get("X-Workspace")).workspace


def suggested_name(user: User) -> str:
    google = SocialAccount.objects.filter(user=user, provider="google").first()
    name = ((google and google.extra_data.get("given_name")) or "").strip()
    name = name or re.match(r"[^\W\d_]*", user.email).group().capitalize()
    return f"{name}'s Space" if name else "My Space"
