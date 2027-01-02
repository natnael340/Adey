from functools import partial

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from adey_apps.rag.handoff import disconnect_member
from adey_apps.users.models import User, WorkspaceMember
from adey_apps.users.workspaces import create_workspace


@receiver(post_save, sender=User)
def give_new_user_a_workspace(sender, instance: User, created, **kwargs):
    if created:
        create_workspace(instance)


@receiver(post_delete, sender=WorkspaceMember)
def disconnect_removed_member(sender, instance: WorkspaceMember, **kwargs):
    # Django clears instance.pk after the delete, so read it now
    transaction.on_commit(partial(disconnect_member, instance.pk))


@receiver(post_save, sender=WorkspaceMember)
def disconnect_member_without_chats(sender, instance: WorkspaceMember, **kwargs):
    if not instance.can_chat:
        transaction.on_commit(partial(disconnect_member, instance.pk))
