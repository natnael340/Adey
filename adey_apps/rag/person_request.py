import logging
from datetime import timedelta

from django.utils.timezone import now

from adey_apps.rag.constants import PERSON_AVAILABLE, PERSON_AWAY, PERSON_CONTACT_SAVED, PERSON_REPLY_PREFIX
from adey_apps.rag.handoff import _push, is_handed_off
from adey_apps.rag.models import Chat, Message, MessageTypeChoices, PersonRequest, PersonRequestReason
from adey_apps.rag.tasks import send_person_alert

logger = logging.getLogger(__name__)

ALERT_AGAIN_AFTER = timedelta(hours=1)
SEEN_WITHIN = timedelta(seconds=120)  # two missed updates from the dashboard socket


def owner_group(user_id: int) -> str:
    return f"owner.{user_id}"


def team_is_available(chat: Chat) -> bool:
    seen_at = chat.user.dashboard_seen_at
    return seen_at is not None and now() - seen_at < SEEN_WITHIN


def open_request(chat: Chat, session_id: str) -> PersonRequest | None:
    return PersonRequest.objects.filter(chat=chat, session_id=session_id).first()


def recently_alerted(request: PersonRequest | None) -> bool:
    return request is not None and now() - request.alerted_at < ALERT_AGAIN_AFTER


def request_person(chat: Chat, session_id: str, reason: str) -> str:
    """Alerts the owner that a customer needs a person and returns what to tell the customer."""
    if is_handed_off(chat, session_id):
        return PERSON_AVAILABLE
    request, _ = alert_team(chat, session_id, reason)
    if request.contact:
        return PERSON_CONTACT_SAVED
    chat.user.refresh_from_db(fields=["dashboard_seen_at"])
    return PERSON_REPLY_PREFIX.get(reason, "") + (PERSON_AVAILABLE if team_is_available(chat) else PERSON_AWAY)


def alert_team(chat: Chat, session_id: str, reason: str) -> tuple[PersonRequest, bool]:
    """Return the waiting request and whether this conversation just started waiting."""
    alert = {"reason": reason, "alerted_at": now()}
    request, created = PersonRequest.objects.get_or_create(chat=chat, session_id=session_id, defaults=alert)
    if created or not recently_alerted(request):
        PersonRequest.objects.filter(pk=request.pk).update(**alert)
        push_waiting(chat, session_id, True)
        _queue_alert(request)
    return request, created


def note_failure(question: Message) -> str | None:
    """Marks a question Adey couldn't answer. On the second in a row, alerts the owner and returns the reply."""
    chat, session_id = question.chat, question.session_id
    Message.objects.filter(pk=question.pk).update(unanswered=True)
    previous = Message.objects.filter(
        chat=chat, session_id=session_id, message_type=MessageTypeChoices.HUMAN, id__lt=question.pk
    ).order_by("-id").first()
    if previous and previous.unanswered and not recently_alerted(open_request(chat, session_id)):
        return request_person(chat, session_id, PersonRequestReason.REPEATED_FAILURE)
    return None


def save_contact(chat: Chat, session_id: str, text: str) -> str:
    request = open_request(chat, session_id)
    if request:
        request.contact = text
        request.save(update_fields=["contact", "updated"])
        _queue_alert(request)
    return PERSON_CONTACT_SAVED


def close_request(chat: Chat, session_id: str) -> None:
    deleted, _ = PersonRequest.objects.filter(chat=chat, session_id=session_id).delete()
    if deleted:
        push_waiting(chat, session_id, False)


def push_waiting(chat: Chat, session_id: str, waiting: bool) -> None:
    _push(owner_group(chat.user_id), {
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
