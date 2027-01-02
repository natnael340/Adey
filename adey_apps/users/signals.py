from django.db.models.signals import post_save
from django.dispatch import receiver
from adey_apps.users.models import User
from adey_apps.users.workspaces import create_workspace


@receiver(post_save, sender=User)
def give_new_user_a_workspace(sender, instance: User, created, **kwargs):
    if created:
        create_workspace(instance)
