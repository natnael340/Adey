from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0025_staff_roles'),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkspaceInvite',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('identifier', models.UUIDField(db_index=True, default=uuid.uuid4, editable=False, unique=True, verbose_name='Identifier')),
                ('email', models.EmailField(blank=True, default='', max_length=254)),
                ('can_chat', models.BooleanField(default=True)),
                ('can_manage_bots', models.BooleanField(default=False)),
                ('workspace', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.workspace')),
            ],
        ),
        migrations.AddConstraint(
            model_name='workspaceinvite',
            constraint=models.CheckConstraint(
                check=models.Q(('can_chat', True), ('can_manage_bots', True), _connector='OR'),
                name='invite_has_some_access',
                violation_error_message='An invite needs Can chat, Can manage bots or both.',
            ),
        ),
    ]
