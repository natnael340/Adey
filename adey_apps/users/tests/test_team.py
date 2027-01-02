from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, BrokenBarrierError
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.utils import timezone
from rest_framework.throttling import ScopedRateThrottle

from adey_apps.rag.factories import ChatFactory
from adey_apps.users.models import Plan, Subscription, SubscriptionOrder, User, Workspace, WorkspaceInvite, WorkspaceMember
from adey_apps.users.views import MemberViewSet
from adey_apps.users.workspaces import create_workspace

pytestmark = pytest.mark.django_db

INVITE_GONE = "This invitation has expired or was already used."


@pytest.fixture(autouse=True)
def setup(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    cache.clear()  # throttle counts
    yield
    cache.clear()


@pytest.fixture
def plan():
    return Plan.objects.create(name="Basic", period=Plan.YEARLY, max_request_per_month=10,
                               max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=0)


@pytest.fixture
def workspace(user):
    return user.workspaces.get()


@pytest.fixture
def staff(workspace, user_factory):
    return WorkspaceMember.objects.create(workspace=workspace, user=user_factory())


@pytest.fixture
def newcomer(plan):
    """Someone who just signed up, so their own workspace is unused."""
    return User.objects.create_user("new@example.com", "pw")


@pytest.fixture
def invite(workspace):
    return WorkspaceInvite.objects.create(workspace=workspace)


def call(user, method, path, data=None, workspace=None):
    client = Client()
    if user:
        client.force_login(user)
    headers = {"HTTP_X_WORKSPACE": str(workspace.identifier)} if workspace else {}
    return getattr(client, method)(f"/api/v1/{path}", data, content_type="application/json", **headers)


def access(member):
    return member.is_admin, member.can_chat, member.can_manage_bots


def expire(invite):
    WorkspaceInvite.objects.filter(pk=invite.pk).update(created=timezone.now() - timedelta(days=7, seconds=1))


def test_only_the_admin_manages_the_team(workspace, staff, invite):
    staff.can_manage_bots = True
    staff.save()
    for method, path in [
        ("get", "workspace/members/"),
        ("patch", f"workspace/members/{staff.pk}/"),
        ("delete", f"workspace/members/{staff.pk}/"),
        ("get", "workspace/invites/"),
        ("post", "workspace/invites/"),
        ("delete", f"workspace/invites/{invite.identifier}/"),
    ]:
        response = call(staff.user, method, path, workspace=workspace)
        assert response.status_code == 403, (method, path)
        assert response.json()["message"] == "Ask your workspace admin for access to this."


def test_members_are_listed_oldest_first(user, workspace, staff):
    admin = workspace.workspacemember_set.get(is_admin=True)
    assert call(user, "get", "workspace/members/").json() == [
        {"id": admin.pk, "email": user.email, "is_admin": True, "can_chat": True, "can_manage_bots": True},
        {"id": staff.pk, "email": staff.user.email, "is_admin": False, "can_chat": True, "can_manage_bots": False},
    ]


def test_admin_changes_and_removes_staff(user, workspace, staff):
    path = f"workspace/members/{staff.pk}/"
    response = call(user, "patch", path, {"can_manage_bots": True})
    assert (response.status_code, response.json()["can_manage_bots"]) == (200, True)
    staff.refresh_from_db()
    assert access(staff) == (False, True, True)
    assert call(staff.user, "get", "rag/messages/", workspace=workspace).status_code == 200

    assert call(user, "delete", path).status_code == 204
    assert call(staff.user, "get", "rag/messages/", workspace=workspace).status_code == 403
    assert staff.user.workspaces.count() == 1  # their own, no extra one


def test_taking_chats_away_closes_open_dashboards(user, staff, mocker, django_capture_on_commit_callbacks):
    disconnect = mocker.patch("adey_apps.users.signals.disconnect_member")
    with django_capture_on_commit_callbacks(execute=True):
        call(user, "patch", f"workspace/members/{staff.pk}/", {"can_chat": False, "can_manage_bots": True})
    disconnect.assert_called_once_with(staff.pk)


def test_both_switches_off_is_refused(user, staff):
    path = f"workspace/members/{staff.pk}/"
    for response in (
        call(user, "patch", path, {"can_chat": False, "can_manage_bots": False}),
        call(user, "patch", path, {"can_chat": False}),
        call(user, "post", "workspace/invites/", {"can_chat": False, "can_manage_bots": False}),
        call(user, "post", "workspace/invites/", {"can_chat": False}),
    ):
        assert response.status_code == 400
        assert response.json()["non_field_errors"][0]["message"] == "Choose at least one."
    staff.refresh_from_db()
    assert access(staff) == (False, True, False)
    assert not WorkspaceInvite.objects.exists()


def test_an_invite_gives_some_access(workspace):
    with pytest.raises(IntegrityError, match="invite_has_some_access"), transaction.atomic():
        WorkspaceInvite.objects.create(workspace=workspace, can_chat=False)


def test_the_admin_cannot_be_changed_or_removed(user, workspace, staff):
    admin = workspace.workspacemember_set.get(is_admin=True)
    path = f"workspace/members/{admin.pk}/"
    assert call(user, "patch", path, {"can_manage_bots": False}).status_code == 404
    assert call(user, "delete", path).status_code == 404
    admin.refresh_from_db()
    assert access(admin) == (True, True, True)

    assert call(user, "patch", f"workspace/members/{staff.pk}/", {"is_admin": True}).status_code == 200
    staff.refresh_from_db()
    assert access(staff) == (False, True, False)


def test_other_workspaces_are_out_of_reach(user, staff, invite, user_factory):
    stranger = user_factory()
    paths = [f"workspace/members/{staff.pk}/", f"workspace/invites/{invite.identifier}/"]
    assert call(stranger, "patch", paths[0], {"can_manage_bots": True}).status_code == 404
    assert [call(stranger, "delete", path).status_code for path in paths] == [404, 404]
    assert call(stranger, "get", "workspace/invites/").json() == []
    staff.refresh_from_db()
    assert access(staff) == (False, True, False)
    assert WorkspaceInvite.objects.filter(pk=invite.pk).exists()


def test_invite_by_email(user, workspace, settings, mailoutbox):
    settings.FRONTEND_DOMAIN, settings.TLS_ENABLED = "app.example.com", True
    workspace.name = "Sara & <b>Sons</b>"
    workspace.save()
    response = call(user, "post", "workspace/invites/", {"email": "sara@shop.com", "can_manage_bots": True})
    assert response.status_code == 201
    invite = WorkspaceInvite.objects.get()
    body = response.json()
    assert body == {
        "identifier": str(invite.identifier), "email": "sara@shop.com", "can_chat": True, "can_manage_bots": True,
        "expires_at": (invite.created + timedelta(days=7)).isoformat().replace("+00:00", "Z"),
    }
    assert call(user, "get", "workspace/invites/").json() == [body]

    message, = mailoutbox
    assert (message.to, message.subject) == (["sara@shop.com"], "You're invited to join a team on Adey")
    assert "You've been invited to join “Sara & <b>Sons</b>” on Adey." in message.body
    assert f"Join the team: https://app.example.com/invite/{invite.identifier}" in message.body
    assert "7 days" in message.body
    html = message.alternatives[0][0]
    assert "Sara &amp; &lt;b&gt;Sons&lt;/b&gt;" in html and "<b>Sons" not in html


@pytest.mark.parametrize("name, shown", [("", "join a team on Adey."), ("x" * 81, f"join “{'x' * 80}” on Adey.")])
def test_invite_email_with_an_empty_or_long_name(user, workspace, mailoutbox, name, shown):
    workspace.name = name
    workspace.save()
    call(user, "post", "workspace/invites/", {"email": "sara@shop.com"})
    assert shown in mailoutbox[0].body


def test_invite_by_link_sends_nothing(user, mailoutbox):
    for data in ({"email": ""}, {}):
        assert call(user, "post", "workspace/invites/", data).status_code == 201
    assert mailoutbox == []


def test_invite_survives_a_broken_queue(user, mocker):
    delay = mocker.patch("adey_apps.users.tasks.send_invite_email.delay", side_effect=OSError)
    response = call(user, "post", "workspace/invites/", {"email": "sara@shop.com"})
    assert response.status_code == 201
    delay.assert_called_once()
    assert call(user, "get", "workspace/invites/").json() == [response.json()]


def test_inviting_again_replaces_the_first(user, user_factory):
    other = WorkspaceInvite.objects.create(workspace=user_factory().workspaces.get(), email="sara@shop.com")
    call(user, "post", "workspace/invites/", {"email": "Sara@shop.com"})
    call(user, "post", "workspace/invites/", {"email": "sara@shop.com", "can_chat": False, "can_manage_bots": True})
    invite, = call(user, "get", "workspace/invites/").json()
    assert (invite["email"], invite["can_chat"], invite["can_manage_bots"]) == ("sara@shop.com", False, True)
    assert WorkspaceInvite.objects.filter(pk=other.pk).exists()

    for _ in range(2):
        call(user, "post", "workspace/invites/", {"email": ""})
    assert len(call(user, "get", "workspace/invites/").json()) == 3


def test_inviting_a_member_is_refused(user, staff):
    response = call(user, "post", "workspace/invites/", {"email": staff.user.email.upper()})
    assert response.status_code == 400
    assert response.json()["email"][0]["message"] == "This person is already on your team."
    assert not WorkspaceInvite.objects.exists()


def test_admin_withdraws_an_invite(user, invite, newcomer):
    assert call(user, "delete", f"workspace/invites/{invite.identifier}/").status_code == 204
    assert call(newcomer, "post", f"invites/{invite.identifier}").status_code == 404


def test_the_link_shows_only_the_workspace_name(workspace, invite):
    response = call(None, "get", f"invites/{invite.identifier}")
    assert (response.status_code, response.json()) == (200, {"workspace": workspace.name})
    assert call(None, "post", f"invites/{invite.identifier}").status_code == 403
    missing = call(None, "get", f"invites/{uuid4()}")
    assert (missing.status_code, missing.json()["message"]) == (404, INVITE_GONE)


@pytest.mark.parametrize("can_chat, can_manage_bots", [(True, False), (False, True), (True, True)])
def test_accept(workspace, newcomer, user_factory, can_chat, can_manage_bots):
    invite = WorkspaceInvite.objects.create(
        workspace=workspace, email="other@example.com", can_chat=can_chat, can_manage_bots=can_manage_bots
    )
    path = f"invites/{invite.identifier}"
    response = call(newcomer, "post", path)
    assert (response.status_code, response.json()) == (
        200, {"identifier": str(workspace.identifier), "name": workspace.name}
    )
    assert access(workspace.workspacemember_set.get(user=newcomer)) == (False, can_chat, can_manage_bots)
    assert not WorkspaceInvite.objects.exists()

    for late in (call(user_factory(), "post", path), call(None, "get", path)):
        assert (late.status_code, late.json()["message"]) == (404, INVITE_GONE)
    assert workspace.workspacemember_set.count() == 2


def _at_once(*requests):
    barrier = Barrier(len(requests))

    def run(request):
        try:
            barrier.wait(timeout=10)
            return call(*request).status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(len(requests)) as pool:
        return sorted(pool.map(run, requests))


def _meet_after(mocker, owner, method):
    """Hold each of two requests after this call until the other gets there too, or is kept out by a lock."""
    original, barrier = getattr(owner, method), Barrier(2)

    def wrapped(*args, **kwargs):
        result = original(*args, **kwargs)
        try:
            barrier.wait(timeout=1)
        except BrokenBarrierError:
            pass
        return result

    mocker.patch.object(owner, method, wrapped)


@pytest.mark.django_db(transaction=True)
def test_accept_works_once_under_load(workspace, invite, user_factory, mocker):
    people = user_factory(), user_factory()
    _meet_after(mocker, WorkspaceMember, "save")
    path = f"invites/{invite.identifier}"
    assert _at_once(*[(person, "post", path) for person in people]) == [200, 404]
    assert workspace.workspacemember_set.count() == 2


@pytest.mark.django_db(transaction=True)
def test_two_admins_can_join_each_other_at_once(user_factory):
    ann, ben = user_factory(), user_factory()
    for _ in range(5):  # opposite lock orders would deadlock
        to_ann, to_ben = (WorkspaceInvite.objects.create(workspace=admin.workspaces.get()) for admin in (ann, ben))
        assert _at_once((ann, "post", f"invites/{to_ben.identifier}"), (ben, "post", f"invites/{to_ann.identifier}")) == [200, 200]
        WorkspaceMember.objects.filter(is_admin=False).delete()


@pytest.mark.django_db(transaction=True)
def test_inviting_one_address_twice_at_once_leaves_one(user, mocker):
    _meet_after(mocker, WorkspaceInvite, "save")
    request = (user, "post", "workspace/invites/", {"email": "sara@shop.com"})
    assert _at_once(request, request) == [201, 201]
    assert WorkspaceInvite.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_someone_removed_from_two_teams_at_once_gets_a_workspace(plan, user_factory, mocker):
    _meet_after(mocker, MemberViewSet, "perform_destroy")
    leaver = user_factory()
    leaver.workspaces.all().delete()
    requests = []
    for admin in (user_factory(), user_factory()):
        member = WorkspaceMember.objects.create(workspace=admin.workspaces.get(), user=leaver)
        requests.append((admin, "delete", f"workspace/members/{member.pk}/"))
    assert _at_once(*requests) == [204, 204]
    assert leaver.workspacemember_set.get().is_admin


def test_expired_invite(user, newcomer, invite):
    expire(invite)
    path = f"invites/{invite.identifier}"
    for response in (call(None, "get", path), call(newcomer, "post", path)):
        assert (response.status_code, response.json()["message"]) == (404, INVITE_GONE)
    assert call(user, "get", "workspace/invites/").json() == []
    assert not newcomer.workspaces.filter(pk=invite.workspace_id).exists()


def test_a_member_opening_the_link_keeps_it(user, workspace, invite):
    response = call(user, "post", f"invites/{invite.identifier}")
    assert (response.status_code, response.json()["identifier"]) == (200, str(workspace.identifier))
    assert WorkspaceInvite.objects.filter(pk=invite.pk).exists()
    assert access(workspace.workspacemember_set.get()) == (True, True, True)


def _name(own):
    own.name = "Shop"
    own.save()


def _paid_plan(own):
    plan = Plan.objects.create(name="Pro", period=Plan.YEARLY, max_request_per_month=10,
                               max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=5)
    Subscription.objects.filter(workspace=own).update(plan=plan)


def _not_its_admin(own):
    own.workspacemember_set.update(is_admin=False)


USES = {
    "untouched": None,
    "name": _name,
    "bot": lambda own: ChatFactory(workspace=own),
    "colleague": lambda own: own.members.add(User.objects.create_user("colleague@example.com", "pw")),
    "order": lambda own: SubscriptionOrder.objects.create(workspace=own, order_id="1"),
    "invite": lambda own: WorkspaceInvite.objects.create(workspace=own),
    "paid plan": _paid_plan,
    "not its admin": _not_its_admin,
}


@pytest.mark.parametrize("use", USES)
def test_joining_drops_only_an_unused_workspace(newcomer, invite, use):
    own = newcomer.workspaces.get()
    if USES[use]:
        USES[use](own)
    assert call(newcomer, "post", f"invites/{invite.identifier}").status_code == 200
    assert Workspace.objects.filter(pk=own.pk).exists() == (use != "untouched")
    assert newcomer.workspaces.filter(pk=invite.workspace_id).exists()


def test_removed_from_the_last_workspace_gets_a_new_one(user, workspace, newcomer, invite, plan):
    call(newcomer, "post", f"invites/{invite.identifier}")
    member = newcomer.workspacemember_set.get()
    assert member.workspace == workspace
    assert call(user, "delete", f"workspace/members/{member.pk}/").status_code == 204
    member = newcomer.workspacemember_set.get()
    assert (member.workspace.name, member.workspace.subscription.plan) == ("", plan)
    assert access(member) == (True, True, True)


def test_joining_uses_up_every_invite_to_that_person(user, workspace, newcomer, invite):
    emailed = WorkspaceInvite.objects.create(workspace=workspace, email=newcomer.email.upper())
    kept = {
        WorkspaceInvite.objects.create(workspace=workspace, email="other@example.com"),
        WorkspaceInvite.objects.create(workspace=workspace),
    }
    assert call(newcomer, "post", f"invites/{invite.identifier}").status_code == 200
    member = workspace.workspacemember_set.get(user=newcomer)
    assert call(user, "delete", f"workspace/members/{member.pk}/").status_code == 204
    assert call(newcomer, "post", f"invites/{emailed.identifier}").status_code == 404
    assert set(WorkspaceInvite.objects.all()) == kept


def test_a_second_workspace_leaves_the_old_subscription_link_alone(newcomer, plan):
    first = newcomer.workspaces.get()
    second = create_workspace(newcomer)
    assert (first.subscription.user, second.subscription.user) == (newcomer, None)
    assert second.subscription.plan == plan


def test_invites_are_limited(user, mocker):
    mocker.patch.dict(ScopedRateThrottle.THROTTLE_RATES, invite="1/hour")
    assert [call(user, "post", "workspace/invites/", {}).status_code for _ in range(2)] == [201, 429]
    assert call(user, "get", "workspace/invites/").status_code == 200
