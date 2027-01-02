import pytest
from allauth.socialaccount.models import SocialAccount
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied

from adey_apps.users.models import Plan, Subscription, User, Workspace, WorkspaceMember
from adey_apps.users.workspaces import get_membership

pytestmark = pytest.mark.django_db


def test_signup_creates_a_workspace_with_the_basic_plan():
    plan = Plan.objects.create(name="Basic", period=Plan.YEARLY, max_request_per_month=10,
                               max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=0)
    user = User.objects.create_user("ann@example.com", "pw")
    workspace = user.workspaces.get()
    assert (workspace.name, workspace.subscription.plan) == ("", plan)
    member = workspace.workspacemember_set.get()
    assert (member.is_admin, member.can_chat, member.can_manage_bots) == (True, True, True)


def test_failed_signup_leaves_no_workspace(mocker):
    Plan.objects.create(name="Basic", period=Plan.YEARLY, max_request_per_month=10,
                        max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=0)
    mocker.patch.object(Subscription.objects, "create", side_effect=OSError)
    with pytest.raises(OSError):
        User.objects.create_user("ann@example.com", "pw")
    assert not Workspace.objects.exists()


def test_superuser_gets_a_workspace_without_a_plan():
    user = User.objects.create_superuser("root@example.com", "pw")
    assert not Subscription.objects.filter(workspace=user.workspaces.get()).exists()


def test_oldest_membership_is_the_default(user):
    first = user.workspaces.get()
    second = Workspace.objects.create(name="Second")
    second.members.add(user)
    assert get_membership(user).workspace == first
    assert get_membership(user, str(second.identifier)).workspace == second


@pytest.mark.parametrize("identifier", ["stranger", "not-a-uuid"])
def test_other_workspaces_are_refused(user, user_factory, identifier):
    if identifier == "stranger":
        identifier = str(user_factory().workspaces.get().identifier)
    with pytest.raises(PermissionDenied, match="You don't have access to this workspace."):
        get_membership(user, identifier)


def test_user_without_a_workspace_is_refused(user):
    user.workspaces.clear()
    with pytest.raises(PermissionDenied):
        get_membership(user)


def test_business_survives_its_owner(chat):
    chat.user.delete()
    chat.refresh_from_db()
    assert chat.user is None and chat.workspace


def test_admin_cannot_add_a_workspace_without_a_plan(client):
    client.force_login(User.objects.create_superuser("root@example.com", "pw"))
    plan = Plan.objects.create(name="Pro", period=Plan.YEARLY, max_request_per_month=10,
                               max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=0)
    data = {
        "name": "Second", "workspacemember_set-TOTAL_FORMS": 0, "workspacemember_set-INITIAL_FORMS": 0,
        "subscription-TOTAL_FORMS": 1, "subscription-INITIAL_FORMS": 0, "subscription-0-status": "active",
    }
    url = reverse("admin:users_workspace_add")
    assert client.get(url).status_code == 200
    assert client.post(url, data).status_code == 200
    assert not Workspace.objects.filter(name="Second").exists()
    assert client.post(url, data | {"subscription-0-plan": plan.pk}).status_code == 302
    assert Workspace.objects.get(name="Second").subscription.plan == plan


def test_me_lists_workspaces_even_with_a_bad_header(logged_in_client, user, user_factory):
    first = user.workspaces.get()
    second = Workspace.objects.create(name="Second")
    second.members.add(user_factory(), user)
    stranger = user_factory().workspaces.get()
    response = logged_in_client.get("/api/v1/user/me", HTTP_X_WORKSPACE=str(stranger.identifier))
    assert response.status_code == 200
    assert response.json()["workspaces"] == [
        {"identifier": str(first.identifier), "name": first.name,
         "is_admin": True, "can_chat": True, "can_manage_bots": True},
        {"identifier": str(second.identifier), "name": "Second",
         "is_admin": False, "can_chat": True, "can_manage_bots": False},
    ]


def test_browser_may_send_the_workspace_header(client, settings):
    response = client.options(
        "/api/v1/rag/chats/", HTTP_ORIGIN=settings.FRONTEND_URLS[0],
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET", HTTP_ACCESS_CONTROL_REQUEST_HEADERS="x-workspace",
    )
    assert "x-workspace" in response["Access-Control-Allow-Headers"]


def _rename(client, workspace, name):
    return client.patch("/api/v1/workspace", {"name": name}, content_type="application/json",
                        HTTP_X_WORKSPACE=str(workspace.identifier))


def test_rename_changes_only_the_named_workspace(logged_in_client, user, user_factory):
    first = user.workspaces.get()
    second = Workspace.objects.create(name="Second")
    WorkspaceMember.objects.create(workspace=second, user=user, is_admin=True, can_chat=True, can_manage_bots=True)
    response = _rename(logged_in_client, second, "Renamed")
    assert response.json() == {"identifier": str(second.identifier), "name": "Renamed"}
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.name, second.name) == ("Test business", "Renamed")

    stranger = user_factory().workspaces.get()
    response = _rename(logged_in_client, stranger, "Taken")
    assert (response.status_code, response.json()) == (403, {"message": "You don't have access to this workspace.", "code": "permission_denied"})
    stranger.refresh_from_db()
    assert stranger.name == "Test business"


@pytest.mark.parametrize("name", ["", "   ", "x" * 257])
def test_rename_needs_a_name(logged_in_client, user, name):
    workspace = user.workspaces.get()
    assert _rename(logged_in_client, workspace, name).status_code == 400
    workspace.refresh_from_db()
    assert workspace.name == "Test business"


@pytest.mark.parametrize("email, extra_data, expected", [
    ("dave@example.com", None, "Dave's Space"),
    ("dave.smith92@example.com", None, "Dave's Space"),
    ("42@example.com", None, "My Space"),
    ("42@example.com", {"given_name": "Sara"}, "Sara's Space"),
    ("dave@example.com", {"given_name": "Sara"}, "Sara's Space"),
    ("dave@example.com", {"given_name": " "}, "Dave's Space"),
    ("dave@example.com", {}, "Dave's Space"),
    ("dave@example.com", {"given_name": "x" * 300}, "x" * 256),
])
def test_suggested_name(client, user_factory, email, extra_data, expected):
    user = user_factory(email=email)
    if extra_data is not None:
        SocialAccount.objects.create(user=user, provider="google", uid="1", extra_data=extra_data)
    client.force_login(user)
    assert client.get("/api/v1/user/me").json()["suggested_workspace_name"] == expected
