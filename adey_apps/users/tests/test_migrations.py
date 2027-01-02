from importlib import import_module

from django.apps import apps
from django.db import connection, migrations
from django.utils import timezone

from adey_apps.rag.models import Chat
from adey_apps.users.models import Plan, Subscription, SubscriptionOrder, User, Workspace, WorkspaceMember

MIGRATION = "adey_apps.users.migrations.0024_workspaces"
ROLES_MIGRATION = "adey_apps.users.migrations.0025_staff_roles"


def create_plan():
    return Plan.objects.create(name="Basic", period=Plan.YEARLY, max_request_per_month=10,
                               max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=0)


def test_previous_backend_can_still_sign_people_up(db):
    plan = create_plan()
    user, = User.objects.bulk_create([User(email="ann@example.com")])
    with connection.cursor() as cursor:
        # pytest uses --no-migrations, so add the trigger and defaults to its model-built schema
        for name in (MIGRATION, ROLES_MIGRATION):
            for operation in import_module(name).Migration.operations:
                if isinstance(operation, migrations.RunSQL):
                    cursor.execute(operation.sql)
        cursor.execute(
            "INSERT INTO users_subscription"
            " (created, updated, user_id, plan_id, status, usage_warning_key, limit_reached_key)"
            " VALUES (now(), now(), %s, %s, 'active', '', '')",
            [user.pk, plan.pk],
        )
    workspace = user.workspaces.get()
    assert (workspace.name, workspace.subscription.user) == ("", user)
    assert workspace.workspacemember_set.get().is_admin


def test_existing_accounts_move_over(db):
    with connection.cursor() as cursor:
        for table in ("users_subscription", "users_subscriptionorder", "rag_chat"):
            cursor.execute(f"ALTER TABLE {table} ALTER COLUMN workspace_id DROP NOT NULL")
    plan, seen_at = create_plan(), timezone.now()
    owner, subscriber, superuser = User.objects.bulk_create([
        User(email="owner@example.com", dashboard_seen_at=seen_at),
        User(email="subscriber@example.com"),
        User(email="root@example.com", is_superuser=True),
    ])
    for business_name in ("Fernhill Cycles", "Newer business"):
        Chat.objects.create(name=business_name, business_name=business_name, user=owner)
    for user in (owner, subscriber):
        Subscription.objects.create(user=user, plan=plan)
    SubscriptionOrder.objects.create(user=owner, order_id="order-1")

    import_module(MIGRATION).give_every_user_a_workspace(apps, None)

    names = [user.workspaces.get().name for user in (owner, subscriber, superuser)]
    assert names == ["Fernhill Cycles", "", ""]
    assert owner.workspacemember_set.get().dashboard_seen_at == seen_at
    for row in (*Subscription.objects.all(), *SubscriptionOrder.objects.all()):
        assert row.workspace == row.user.workspaces.get()


def test_first_member_becomes_the_admin(db):
    users = User.objects.bulk_create([User(email=f"{name}@example.com") for name in ("ann", "ben", "cat")])
    ann, ben, cat = users
    shop, studio = Workspace.objects.create(name="Shop"), Workspace.objects.create(name="Studio")
    for workspace, user in ((shop, ann), (studio, cat), (shop, ben), (studio, ann)):
        workspace.members.add(user)

    import_module(ROLES_MIGRATION).make_first_members_admins(apps, None)

    for workspace, admin, other in ((shop, ann, ben), (studio, cat, ann)):
        access = WorkspaceMember.objects.filter(workspace=workspace).order_by("id")
        assert list(access.values_list("user", "is_admin", "can_chat", "can_manage_bots")) == [
            (admin.pk, True, True, True), (other.pk, False, True, True),
        ]
