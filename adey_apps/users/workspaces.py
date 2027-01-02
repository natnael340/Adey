import re

from allauth.socialaccount.models import SocialAccount
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import BasePermission

from adey_apps.users.models import (
    INVITE_LIFETIME, Plan, Subscription, User, Workspace, WorkspaceInvite, WorkspaceMember
)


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
            # one-to-one and only for the old backend, so a second workspace leaves it empty
            linked = Subscription.objects.filter(user=user).exists()
            Subscription.objects.create(workspace=workspace, user=None if linked else user, plan=plan)
    return workspace


class InviteGone(NotFound):
    default_detail = "This invitation has expired or was already used."


def open_invites():
    return WorkspaceInvite.objects.filter(created__gt=timezone.now() - INVITE_LIFETIME)


def accept_invite(user: User, identifier) -> Workspace:
    administered = Workspace.objects.filter(workspacemember__user=user, workspacemember__is_admin=True)
    invited_to = WorkspaceInvite.objects.filter(identifier=identifier).values("workspace")
    with transaction.atomic():
        # Lock order: user, workspaces by id, invite. The workspace locks also keep
        # a bot, order or invite from being added to a workspace about to be deleted.
        User.objects.select_for_update(no_key=True).get(pk=user.pk)
        list(Workspace.objects.select_for_update().order_by("pk").filter(
            Q(pk__in=administered.values("pk")) | Q(pk__in=invited_to)
        ))
        invite = (
            open_invites().select_for_update(of=("self",)).select_related("workspace")
            .filter(identifier=identifier).first()
        )
        if invite is None:
            raise InviteGone()
        workspace = invite.workspace
        if workspace.workspacemember_set.filter(user=user).exists():
            return workspace
        WorkspaceMember.objects.create(
            workspace=workspace, user=user, can_chat=invite.can_chat, can_manage_bots=invite.can_manage_bots
        )
        # also the others to this person, or they could come back after being removed
        workspace.workspaceinvite_set.filter(Q(pk=invite.pk) | Q(email__iexact=user.email)).delete()
        # only a workspace that was never used
        administered.filter(
            name="", chat=None, subscriptionorder=None, workspaceinvite=None
        ).exclude(
            members__in=User.objects.exclude(pk=user.pk)
        ).exclude(subscription__plan__price__gt=0).delete()
    return workspace


def suggested_name(user: User) -> str:
    google = SocialAccount.objects.filter(user=user, provider="google").first()
    name = ((google and google.extra_data.get("given_name")) or "").strip()
    name = name or re.match(r"[^\W\d_]*", user.email).group().capitalize()
    return f"{name}'s Space" if name else "My Space"
