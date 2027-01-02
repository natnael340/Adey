import re

from allauth.socialaccount.models import SocialAccount
from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from adey_apps.users.models import Plan, Subscription, User, Workspace, WorkspaceMember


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


def request_member(request) -> WorkspaceMember:
    return get_membership(request.user, request.headers.get("X-Workspace"))


def request_workspace(request) -> Workspace:
    return request_member(request).workspace


class HasAccess(BasePermission):
    """List IsAuthenticated before these: an anonymous user has no membership to look up."""
    message = "Ask your workspace admin for access to this."
    access: str

    def has_permission(self, request, view):
        return getattr(request_member(request), self.access)


class CanChat(HasAccess):
    access = "can_chat"


class CanManageBots(HasAccess):
    access = "can_manage_bots"


class IsWorkspaceAdmin(HasAccess):
    access = "is_admin"


def create_workspace(user: User) -> Workspace:
    plan = None if user.is_superuser else Plan.objects.get(name="Basic", period=Plan.YEARLY)
    with transaction.atomic():
        workspace = Workspace.objects.create()
        WorkspaceMember.objects.create(
            workspace=workspace, user=user, is_admin=True, can_chat=True, can_manage_bots=True
        )
        if plan:
            Subscription.objects.create(workspace=workspace, user=user, plan=plan)
    return workspace


def suggested_name(user: User) -> str:
    google = SocialAccount.objects.filter(user=user, provider="google").first()
    name = ((google and google.extra_data.get("given_name")) or "").strip()
    name = name or re.match(r"[^\W\d_]*", user.email).group().capitalize()
    return f"{name}'s Space" if name else "My Space"
