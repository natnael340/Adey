from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def attach_chats(apps, schema_editor):
    memberships = apps.get_model("users", "WorkspaceMember").objects.filter(user=models.OuterRef("user"))
    apps.get_model("rag", "Chat").objects.update(
        workspace=models.Subquery(memberships.order_by("id").values("workspace")[:1])
    )


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0024_workspaces'),
        ('rag', '0039_remove_agent_tool'),
    ]

    operations = [
        migrations.AddField(
            model_name='chat',
            name='workspace',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, to='users.workspace'),
        ),
        # the old backend keeps adding bots while a release rolls out, without naming workspace_id
        migrations.RunSQL(
            "CREATE TRIGGER fill_workspace BEFORE INSERT ON rag_chat"
            " FOR EACH ROW EXECUTE FUNCTION fill_workspace_from_user()",
            reverse_sql="DROP TRIGGER fill_workspace ON rag_chat",
        ),
        migrations.RunPython(attach_chats, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='chat',
            name='workspace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.workspace'),
        ),
        migrations.AlterField(
            model_name='chat',
            name='user',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL),
        ),
        migrations.RemoveConstraint(
            model_name='chat',
            name='unique_together_slug_and_user',
        ),
        migrations.AddConstraint(
            model_name='chat',
            constraint=models.UniqueConstraint(fields=('slug', 'workspace'), name='unique_together_slug_and_workspace'),
        ),
    ]
