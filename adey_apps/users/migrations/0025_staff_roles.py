from django.db import migrations, models


def make_first_members_admins(apps, schema_editor):
    members = apps.get_model("users", "WorkspaceMember").objects
    first = members.values("workspace").annotate(first=models.Min("id")).values("first")
    # everyone could do everything before there were roles
    # update each row only once: a second update leaves trigger events that stop Postgres adding the constraints
    members.exclude(pk__in=first).update(can_chat=True, can_manage_bots=True)
    members.filter(pk__in=first).update(is_admin=True, can_chat=True, can_manage_bots=True)


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0024_workspaces'),
    ]

    operations = [
        migrations.AddField(
            model_name='workspacemember',
            name='is_admin',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='workspacemember',
            name='can_chat',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='workspacemember',
            name='can_manage_bots',
            field=models.BooleanField(default=False),
        ),
        # the old backend and the fill_workspace trigger add members without these columns,
        # and always for the person who signed up
        migrations.RunSQL(
            """
            ALTER TABLE users_workspacemember
                ALTER COLUMN is_admin SET DEFAULT true,
                ALTER COLUMN can_chat SET DEFAULT true,
                ALTER COLUMN can_manage_bots SET DEFAULT true
            """,
            reverse_sql="""
            ALTER TABLE users_workspacemember
                ALTER COLUMN is_admin DROP DEFAULT,
                ALTER COLUMN can_chat DROP DEFAULT,
                ALTER COLUMN can_manage_bots DROP DEFAULT
            """,
        ),
        migrations.RunPython(make_first_members_admins, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='workspacemember',
            constraint=models.UniqueConstraint(
                condition=models.Q(('is_admin', True)), fields=('workspace',), name='one_admin_per_workspace',
                violation_error_message='A workspace has one admin.',
            ),
        ),
        migrations.AddConstraint(
            model_name='workspacemember',
            constraint=models.CheckConstraint(
                check=models.Q(('is_admin', False), models.Q(('can_chat', True), ('can_manage_bots', True)), _connector='OR'),
                name='admin_has_all_access',
                violation_error_message='An admin needs both Can chat and Can manage bots.',
            ),
        ),
        migrations.AddConstraint(
            model_name='workspacemember',
            constraint=models.CheckConstraint(
                check=models.Q(('can_chat', True), ('can_manage_bots', True), _connector='OR'),
                name='member_has_some_access',
                violation_error_message='A member needs Can chat, Can manage bots or both.',
            ),
        ),
    ]
