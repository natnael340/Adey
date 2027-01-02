import logging
from datetime import timedelta

from django.db import transaction
from django.utils.timezone import now

from adey_apps.rag.constants import PERSON_AVAILABLE, PERSON_AWAY, PERSON_CONTACT_SAVED, PERSON_REPLY_PREFIX
from adey_apps.rag.handoff import _push, is_handed_off
from adey_apps.rag.models import Chat, Message, MessageTypeChoices, PersonRequest, PersonRequestReason
from adey_apps.rag.tasks import send_person_alert
from adey_apps.users.models import WorkspaceMember

logger = logging.getLogger(__name__)

ALERT_AGAIN_AFTER = timedelta(hours=1)
SEEN_WITHIN = timedelta(seconds=120)  # two missed updates from the dashboard socket


def workspace_group(workspace_id: int) -> str:
    return f"workspace.{workspace_id}"


def team_is_available(chat: Chat) -> bool:
    return WorkspaceMember.objects.filter(
        workspace_id=chat.workspace_id, dashboard_seen_at__gt=now() - SEEN_WITHIN
    ).exists()


def open_request(chat: Chat, session_id: str) -> PersonRequest | None:
    return PersonRequest.objects.filter(chat=chat, session_id=session_id).first()


def recently_alerted(request: PersonRequest | None) -> bool:
    return request is not None and now() - request.alerted_at < ALERT_AGAIN_AFTER


def request_person(
    chat: Chat, session_id: str, reason: str, *, contact: str = "", language: str | None = None
) -> str:
    """Alerts the team that a customer needs a person and returns what to tell the customer."""
    language = language or chat.session_language(session_id)
    if is_handed_off(chat, session_id):
        return PERSON_AVAILABLE[language]
    alert = {"reason": reason, "alerted_at": now()}
    request, created = PersonRequest.objects.get_or_create(
        chat=chat, session_id=session_id, defaults={**alert, "contact": contact}
    )
    if created or (not contact and not recently_alerted(request)):
        PersonRequest.objects.filter(pk=request.pk).update(**alert)
        push_waiting(chat, session_id, True)
        _queue_alert(request)
    if request.contact:
        return PERSON_CONTACT_SAVED[language]
    prefix = PERSON_REPLY_PREFIX[reason][language] if reason in PERSON_REPLY_PREFIX else ""
    return prefix + (PERSON_AVAILABLE if team_is_available(chat) else PERSON_AWAY)[language]


def note_failure(question: Message) -> str | None:
    """Marks a question Adey couldn't answer. On the second in a row, alerts the team and returns the reply."""
    chat, session_id = question.chat, question.session_id
    Message.objects.filter(pk=question.pk).update(unanswered=True)
    previous = Message.objects.filter(
        chat=chat, session_id=session_id, message_type=MessageTypeChoices.HUMAN, id__lt=question.pk
    ).order_by("-id").first()
    repeated = question.unanswered or (previous and previous.unanswered)
    if repeated and not recently_alerted(open_request(chat, session_id)):
        return request_person(chat, session_id, PersonRequestReason.REPEATED_FAILURE)
    return None


def save_contact(
    chat: Chat, session_id: str, text: str, *, after_commit: bool = False, language: str | None = None
) -> str:
    request = open_request(chat, session_id)
    if request:
        request.contact = text
        request.save(update_fields=["contact", "updated"])
        if after_commit:
            transaction.on_commit(lambda: _queue_alert(request))
        else:
            _queue_alert(request)
    return PERSON_CONTACT_SAVED[language or chat.session_language(session_id)]


def close_request(chat: Chat, session_id: str) -> None:
    deleted, _ = PersonRequest.objects.filter(chat=chat, session_id=session_id).delete()
    if deleted:
        push_waiting(chat, session_id, False)


def push_waiting(chat: Chat, session_id: str, waiting: bool) -> None:
    _push(workspace_group(chat.workspace_id), {
        "type": "waiting",
        "bot_slug": chat.slug,
        "session_id": session_id,
        "waiting": waiting,
    })


def _queue_alert(request: PersonRequest) -> None:
    try:
        send_person_alert.delay(request.pk)
    except Exception:
        # the request is saved and shows in the inbox; the customer still needs a reply
        logger.exception("could not queue the alert for person request %s", request.pk)
