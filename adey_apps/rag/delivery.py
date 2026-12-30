from datetime import timedelta

from django.db import transaction
from django.utils.timezone import now

from adey_apps.rag.handoff import notify_agent
from adey_apps.rag.models import Message, MessageTypeChoices
from adey_apps.rag.serializers import MessageSerializer


def snapshot(chat, session_id, after):
    rows = Message.objects.filter(chat=chat, session_id=session_id, id__gt=after).order_by("id")
    return {"type": "snapshot", "messages": MessageSerializer(rows, many=True).data}


def claim(chat, session_id, client_id, text, handed_off, allowed):
    """Return a question only to the worker responsible for answering it."""
    turn = Message.objects.filter(chat=chat, session_id=session_id, client_id=client_id)
    questions = turn.filter(message_type=MessageTypeChoices.HUMAN)
    question = questions.first()
    quota_error = {"type": "error", "message": "Request quota limit reached!", "client_id": client_id}
    if not question:
        if not handed_off and not allowed(chat.user):
            return None, quota_error
        question, created = Message.objects.get_or_create(
            chat=chat, session_id=session_id, client_id=client_id, message_type=MessageTypeChoices.HUMAN,
            defaults={"message": text, "delivery": "done" if handed_off else "processing"},
        )
        if created:
            notify_agent(question)
            if not handed_off:
                return question, {"type": "ack", "id": question.pk, "client_id": client_id}

    frame = {"id": question.pk, "client_id": client_id}
    if question.message != text:
        return None, {**frame, "type": "error", "message": "Message ID already used."}
    if question.delivery == "done":
        reply = turn.filter(message_type=MessageTypeChoices.AI).first()
        if reply:
            return None, {"type": "message", **MessageSerializer(reply).data}
        return None, {**frame, "type": "done"}

    # Recover abandoned work after a worker crash. The timestamp also fences out a late result.
    if question.delivery == "failed" or question.updated < now() - timedelta(minutes=3):
        if not handed_off and not allowed(chat.user):
            return None, quota_error
        stamp = now()
        if questions.filter(updated=question.updated, delivery=question.delivery).update(
            delivery="done" if handed_off else "processing", updated=stamp
        ):
            question.updated = stamp
            if handed_off:
                return None, {**frame, "type": "done"}
            return question, {**frame, "type": "ack"}
    return None, {**frame, "type": "pending"}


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
    notify_agent(reply)
    return {"type": "message", **MessageSerializer(reply).data}
