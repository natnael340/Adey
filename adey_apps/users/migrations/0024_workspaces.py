from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


def give_every_user_a_workspace(apps, schema_editor):
    User, Workspace, WorkspaceMember, Subscription, SubscriptionOrder = (
        apps.get_model("users", name)
        for name in ("User", "Workspace", "WorkspaceMember", "Subscription", "SubscriptionOrder")
    )
    chats = apps.get_model("rag", "Chat").objects.order_by("id")
    for user in User.objects.order_by("id"):
        business_name = chats.filter(user_id=user.pk).values_list("business_name", flat=True).first()
        workspace = Workspace.objects.create(name=business_name or "")
        WorkspaceMember.objects.create(
            workspace=workspace, user=user, dashboard_seen_at=user.dashboard_seen_at
        )
        Subscription.objects.filter(user_id=user.pk).update(workspace=workspace)
        SubscriptionOrder.objects.filter(user_id=user.pk).update(workspace=workspace)


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0023_subscription_usage_warnings'),
        ('rag', '0039_remove_agent_tool'),
    ]

    operations = [
        migrations.CreateModel(
            name='Workspace',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('identifier', models.UUIDField(db_index=True, default=uuid.uuid4, editable=False, unique=True, verbose_name='Identifier')),
                ('name', models.CharField(blank=True, default='', max_length=256)),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='WorkspaceMember',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('dashboard_seen_at', models.DateTimeField(blank=True, null=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ('workspace', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.workspace')),
            ],
        ),
        migrations.AddField(
            model_name='workspace',
            name='members',
            field=models.ManyToManyField(related_name='workspaces', through='users.WorkspaceMember', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddConstraint(
            model_name='workspacemember',
            constraint=models.UniqueConstraint(fields=('workspace', 'user'), name='unique_together_workspace_and_user'),
        ),
        migrations.AddField(
            model_name='subscription',
            name='workspace',
            field=models.OneToOneField(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='subscription', to='users.workspace'),
        ),
        migrations.AddField(
            model_name='subscriptionorder',
            name='workspace',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, to='users.workspace'),
        ),
        # the old backend keeps adding accounts and bots while a release rolls out, without naming workspace_id
        migrations.RunSQL(
            """
            CREATE FUNCTION fill_workspace_from_user() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.workspace_id IS NULL THEN
                    SELECT workspace_id INTO NEW.workspace_id FROM users_workspacemember
                        WHERE user_id = NEW.user_id ORDER BY id LIMIT 1;
                    IF NEW.workspace_id IS NULL THEN
                        INSERT INTO users_workspace (created, updated, identifier, name)
                            VALUES (now(), now(), gen_random_uuid(), '')
                            RETURNING id INTO NEW.workspace_id;
                        INSERT INTO users_workspacemember (created, updated, workspace_id, user_id)
                            VALUES (now(), now(), NEW.workspace_id, NEW.user_id);
                    END IF;
                END IF;
                RETURN NEW;
            END $$
            """,
            reverse_sql="DROP FUNCTION fill_workspace_from_user()",
        ),
        migrations.RunSQL(
            "CREATE TRIGGER fill_workspace BEFORE INSERT ON users_subscription"
            " FOR EACH ROW EXECUTE FUNCTION fill_workspace_from_user()",
            reverse_sql="DROP TRIGGER fill_workspace ON users_subscription",
        ),
        migrations.RunSQL(
            "CREATE TRIGGER fill_workspace BEFORE INSERT ON users_subscriptionorder"
            " FOR EACH ROW EXECUTE FUNCTION fill_workspace_from_user()",
            reverse_sql="DROP TRIGGER fill_workspace ON users_subscriptionorder",
        ),
        migrations.RunPython(give_every_user_a_workspace, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='subscription',
            name='workspace',
            field=models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='subscription', to='users.workspace'),
        ),
        migrations.AlterField(
            model_name='subscriptionorder',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.workspace'),
        ),
        migrations.AlterField(
            model_name='subscription',
            name='user',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='subscription', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='subscriptionorder',
            name='user',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL),
        ),
    ]
