import os

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from adey_apps.rag.models import HumanHandOff, Resource
from adey_apps.rag.person_request import close_request

@receiver(post_delete, sender=Resource)
def delete_resource_file_on_delete(sender, instance: Resource, **kwargs):
    """
    Deletes file from filesystem
    when corresponding `Resource` object is deleted.
    """
    instance.document.delete(save=False)


@receiver(post_save, sender=HumanHandOff)
def close_person_request_on_takeover(sender, instance: HumanHandOff, **kwargs):
    if instance.is_handoff:
        close_request(instance.bot, instance.session_id)
