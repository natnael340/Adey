import pytest
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied

from adey_apps.users.models import Plan, Subscription, User, Workspace
from adey_apps.users.workspaces import get_membership

pytestmark = pytest.mark.django_db


def test_signup_creates_a_workspace_with_the_basic_plan():
    plan = Plan.objects.create(name="Basic", period=Plan.YEARLY, max_request_per_month=10,
                               max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=0)
    user = User.objects.create_user("ann@example.com", "pw")
    workspace = user.workspaces.get()
    assert (workspace.name, workspace.subscription.plan) == ("", plan)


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
