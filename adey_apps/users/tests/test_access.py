import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly

from adey_apps.rag import urls as rag_urls
from adey_apps.rag.models import WidgetPreference
from adey_apps.users import urls as users_urls
from adey_apps.users.models import Plan, Subscription, User, WorkspaceMember
from adey_apps.users.views import InviteView, UserDetailView
from adey_apps.users.workspaces import HasAccess

pytestmark = pytest.mark.django_db

CHATS, BOTS, ADMIN = "can_chat", "can_manage_bots", "is_admin"
ENDPOINTS = [
    ("get", "rag/messages/", {CHATS}),
    ("post", "rag/{slug}/a/handoff/", {CHATS}),
    ("post", "rag/{slug}/a/handoff/reply/", {CHATS}),
    ("get", "rag/messages/{slug}/a/", {CHATS}),
    ("get", "rag/chats/", {CHATS, BOTS}),  # Messages needs the bots' names and pictures
    ("get", "rag/chats/{slug}/", {BOTS}),
    ("post", "rag/chat/", {BOTS}),
    ("patch", "rag/chat/{slug}/", {BOTS}),
    ("get", "rag/chat/{slug}/build", {BOTS}),
    ("get", "rag/dashboard/", {BOTS}),
    ("get", "rag/skills/", {BOTS}),
    ("get", "rag/{slug}/skills/", {BOTS}),
    ("get", "rag/{slug}/resource/", {BOTS}),
    ("get", "rag/widget/preferences/", {BOTS}),
    ("post", "rag/chat/{slug}/preference/{uuid}/", {BOTS}),
    ("patch", "workspace", {ADMIN}),
    ("get", "user/subscription", {ADMIN}),
]


@pytest.fixture
def workspace(chat):
    plan = Plan.objects.create(name="Basic", period=Plan.YEARLY, max_request_per_month=10,
                               max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=0)
    Subscription.objects.create(workspace=chat.workspace, plan=plan)
    return chat.workspace


@pytest.fixture
def staff(workspace, user_factory):
    return WorkspaceMember.objects.create(workspace=workspace, user=user_factory())


@pytest.fixture
def call(client, chat, workspace, mocker):
    mocker.patch("adey_apps.rag.views.index_chat")
    # bulk_create skips the check of the theme's contents
    preference, = WidgetPreference.objects.bulk_create([WidgetPreference(name="Ocean", is_public=True)])

    def call(user, method, path):
        client.force_login(user)
        return getattr(client, method)(
            f"/api/v1/{path.format(slug=chat.slug, uuid=preference.identifier)}",
            content_type="application/json", HTTP_X_WORKSPACE=str(workspace.identifier),
        )

    return call


@pytest.mark.parametrize("method, path, needs", ENDPOINTS)
@pytest.mark.parametrize("access", [CHATS, BOTS])
def test_staff_reach_only_what_they_were_given(call, staff, access, method, path, needs):
    staff.can_chat, staff.can_manage_bots = access == CHATS, access == BOTS
    staff.save()
    response = call(staff.user, method, path)
    if access in needs:
        assert response.status_code != 403
    else:
        assert response.status_code == 403
        assert response.json()["message"] == "Ask your workspace admin for access to this."


@pytest.mark.parametrize("method, path, needs", ENDPOINTS)
def test_admin_reaches_everything(call, chat, method, path, needs):
    assert call(chat.user, method, path).status_code != 403


def test_every_signed_in_endpoint_names_its_access():
    views = {pattern.callback.cls for pattern in (*rag_urls.urlpatterns, *users_urls.urlpatterns)}
    signed_in = {view for view in views if {IsAuthenticated, IsAuthenticatedOrReadOnly} & set(view.permission_classes)}
    named = {view for view in signed_in if any(issubclass(p, HasAccess) for p in view.permission_classes)}
    assert signed_in - named == {UserDetailView, InviteView}
    # the access lookup fails on an anonymous user
    assert all(view.permission_classes[0] is IsAuthenticated for view in named)


@pytest.mark.parametrize("path", ["rag/chats/", "rag/messages/", "workspace"])
def test_signed_out_visitors_are_asked_to_sign_in(client, path):
    response = client.options(f"/api/v1/{path}")
    assert (response.status_code, response.json()["code"]) == (403, "not_authenticated")


def _refused(constraint, member):
    with pytest.raises(IntegrityError, match=constraint), transaction.atomic():
        member.save()


def test_a_workspace_has_one_admin(staff):
    staff.is_admin = staff.can_manage_bots = True
    _refused("one_admin_per_workspace", staff)


@pytest.mark.parametrize("switch", [CHATS, BOTS])
def test_an_admin_keeps_every_switch(user, switch):
    admin = user.workspacemember_set.get()
    setattr(admin, switch, False)
    _refused("admin_has_all_access", admin)


def test_a_member_can_do_something(staff):
    staff.can_chat = False
    _refused("member_has_some_access", staff)


@pytest.fixture
def save_members(client, workspace):
    """Save the workspace's page in the Django admin, with these fields for each member's row."""
    client.force_login(User.objects.create_superuser("root@example.com", "pw"))

    def save(*rows):
        subscription = workspace.subscription
        saved = sum(member.pk is not None for member, _ in rows)
        data = {
            "name": "Team", "workspacemember_set-TOTAL_FORMS": len(rows), "workspacemember_set-INITIAL_FORMS": saved,
            "subscription-TOTAL_FORMS": 1, "subscription-INITIAL_FORMS": 1, "subscription-0-id": subscription.pk,
            "subscription-0-workspace": workspace.pk, "subscription-0-plan": subscription.plan_id,
            "subscription-0-status": "active",
        }
        for i, (member, ticked) in enumerate(rows):
            fields = {"id": member.pk or "", "workspace": workspace.pk, "user": member.user_id, **dict.fromkeys(ticked, "on")}
            data |= {f"workspacemember_set-{i}-{name}": value for name, value in fields.items()}
        return client.post(reverse("admin:users_workspace_change", args=[workspace.pk]), data)

    return save


EVERYTHING = (ADMIN, CHATS, BOTS)


@pytest.mark.parametrize("old_row", [("DELETE", *EVERYTHING), (CHATS,)], ids=["deleted", "kept as staff"])
@pytest.mark.parametrize("staff_joined_first", [False, True])
def test_django_admin_can_replace_the_admin(save_members, workspace, staff, old_row, staff_joined_first):
    old = workspace.workspacemember_set.get(is_admin=True)
    if staff_joined_first:  # rows are saved oldest first
        WorkspaceMember.objects.filter(pk=old.pk).update(is_admin=False)
        WorkspaceMember.objects.filter(pk=staff.pk).update(is_admin=True, can_manage_bots=True)
        old, staff = staff, old
    rows = sorted([(old, old_row), (staff, EVERYTHING)], key=lambda row: row[0].pk)
    assert save_members(*rows).status_code == 302
    admin = workspace.workspacemember_set.get(is_admin=True)
    assert (admin.pk, admin.can_chat, admin.can_manage_bots) == (staff.pk, True, True)
    assert WorkspaceMember.objects.filter(pk=old.pk).exists() == ("DELETE" not in old_row)


def test_django_admin_keeps_the_user_of_an_existing_row(save_members, workspace, staff, user_factory):
    admin, before, newcomer = workspace.workspacemember_set.get(is_admin=True), staff.user, user_factory()
    staff.user = newcomer
    assert save_members((admin, EVERYTHING), (staff, (CHATS, BOTS))).status_code == 302
    staff.refresh_from_db()
    assert (staff.user, staff.can_manage_bots) == (before, True)


def test_django_admin_replaces_someone_with_a_new_row(save_members, workspace, staff, user_factory):
    admin, newcomer = workspace.workspacemember_set.get(is_admin=True), user_factory()
    new = WorkspaceMember(workspace=workspace, user=newcomer)
    assert save_members((admin, EVERYTHING), (staff, ("DELETE", CHATS)), (new, (CHATS,))).status_code == 302
    assert set(workspace.members.all()) == {admin.user, newcomer}


def test_django_admin_explains_a_second_admin(save_members, workspace, staff):
    old = workspace.workspacemember_set.get(is_admin=True)
    response = save_members((old, EVERYTHING), (staff, EVERYTHING))
    assert response.status_code == 200
    assert "A workspace has one admin." in response.content.decode()
    assert workspace.workspacemember_set.get(is_admin=True) == old
