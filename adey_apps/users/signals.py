from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from adey_apps.users.models import User, Subscription, Plan, Workspace


@receiver(post_save, sender=User)
def create_workspace(sender, instance: User, created, **kwargs):
    if not created:
        return
    plan = None if instance.is_superuser else Plan.objects.get(name="Basic", period=Plan.YEARLY)
    with transaction.atomic():
        workspace = Workspace.objects.create()
        workspace.members.add(instance)
        if plan:
            Subscription.objects.create(workspace=workspace, user=instance, plan=plan)
