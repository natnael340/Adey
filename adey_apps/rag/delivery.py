from datetime import timedelta

from django.db import transaction
from django.utils.timezone import now

from adey_apps.rag.handoff import push_message
from adey_apps.rag.models import Message, MessageTypeChoices
from adey_apps.rag.serializers import MessageSerializer


def snapshot(chat, session_id, after):
    rows = Message.objects.filter(chat=chat, session_id=session_id, id__gt=after).order_by("id")
    return {"type": "snapshot", "messages": MessageSerializer(rows, many=True).data}


def reclaim(question, text):
    """The caller holds the question lock. Only failed or abandoned work can restart."""
    if question.message != text or question.delivery == "done":
        return False
    if question.delivery == "processing" and question.updated >= now() - timedelta(minutes=3):
        return False
    question.delivery = "processing"
    question.save(update_fields=["delivery", "updated"])
    return True


def receipt(question, text, should_answer):
    frame = {"id": question.pk, "client_id": question.client_id}
    if question.message != text:
        return {**frame, "type": "error", "message": "Message ID already used."}
    if should_answer:
        return {**frame, "type": "ack"}
    if question.delivery != "done":
        return {**frame, "type": "pending"}
    reply = Message.objects.filter(
        chat=question.chat, session_id=question.session_id, client_id=question.client_id,
        message_type=MessageTypeChoices.AI,
    ).first()
    if reply:
        return {"type": "message", **MessageSerializer(reply).data}
    return {**frame, "type": "done"}


def finish(question, result=None, handed_off=False):
    frame = {"client_id": question.client_id, "id": question.pk}
    with transaction.atomic():
        active = Message.objects.filter(pk=question.pk, updated=question.updated, delivery="processing")
        if not active.update(delivery="done" if handed_off or result else "failed"):
            return {**frame, "type": "pending"}
        if handed_off:
            return {**frame, "type": "done"}
        if not result:
            return {**frame, "type": "error", "message": "Server error!"}
        reply = Message.objects.create(
            chat=question.chat, session_id=question.session_id, client_id=question.client_id,
            message_type=MessageTypeChoices.AI, message=result.answer, sources=result.sources,
        )
    push_message(reply)
    return {"type": "message", **MessageSerializer(reply).data}
