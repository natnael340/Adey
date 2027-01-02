import factory
from django.db.models.signals import post_save
from adey_apps.users.models import User, Workspace, WorkspaceMember


@factory.django.mute_signals(post_save)
class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User

    email = factory.Faker("email")

    # post_save is muted here, so the signal doesn't run
    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        user = super()._create(model_class, *args, **kwargs)
        WorkspaceMember.objects.create(
            workspace=Workspace.objects.create(name="Test business"), user=user,
            is_admin=True, can_chat=True, can_manage_bots=True,
        )
        return user
