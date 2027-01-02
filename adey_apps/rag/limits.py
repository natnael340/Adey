import logging
import re

from django.db import transaction
from django.utils import timezone

from adey_apps.rag.constants import PERSON_AVAILABLE, PERSON_AWAY, PERSON_CONTACT_SAVED
from adey_apps.rag.delivery import reclaim
from adey_apps.rag.handoff import is_handed_off, post_to_customer, push_message
from adey_apps.rag.models import Message, MessageTypeChoices, PersonRequest, PersonRequestReason
from adey_apps.rag.person_request import request_person, save_contact
from adey_apps.users.models import Subscription
from adey_apps.users.tasks import send_usage_warning

logger = logging.getLogger(__name__)


def receive_question(chat, session_id: str, text: str, *, client_id=None) -> tuple[Message, bool]:
    """Return the saved message and whether the assistant should answer."""
    with transaction.atomic():
        # Serialize requests across the workspace's bots, without locking the shared plan.
        subscription = (
            Subscription.objects.select_for_update(of=("self",))
            .select_related("plan")
            .filter(workspace_id=chat.workspace_id).first()
        )
        visitor = {"chat": chat, "session_id": session_id, "message_type": MessageTypeChoices.HUMAN}
        if client_id:
            question, created = Message.objects.select_for_update().get_or_create(
                **visitor, client_id=client_id, defaults={"message": text, "delivery": "processing"}
            )
            if not created and not reclaim(question, text):
                return question, False
        else:
            question = Message.objects.create(**visitor, message=text)
            created = True

        month_start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        used = Message.objects.filter(
            chat__workspace_id=chat.workspace_id, message_type=MessageTypeChoices.HUMAN, created__gte=month_start
        ).count()
        limit = subscription.plan.max_request_per_month if subscription else 0
        # Deleting a bot can bring the count below a threshold we've already announced.
        warning_field = "limit_reached_key" if used >= limit else "usage_warning_key"
        warning_key = f"{month_start:%Y-%m}:{limit}"
        notify = (
            subscription is not None
            and used >= limit * 4 // 5
            and getattr(subscription, warning_field) != warning_key
        )
        if notify:
            setattr(subscription, warning_field, warning_key)
            subscription.save(update_fields=[warning_field])

    if created:
        push_message(question)
    if notify:
        try:
            admins = chat.workspace.workspacemember_set.filter(is_admin=True)
            for email in admins.values_list("user__email", flat=True):
                send_usage_warning.delay(email, used, limit)
        except Exception:
            logger.exception("Could not queue monthly usage warning for workspace %s", chat.workspace_id)

    if not is_handed_off(chat, session_id):
        if used <= limit:
            return question, True
        notice = _pass_to_team(question)
        if not client_id:
            return notice, False
    if client_id:
        question.delivery = "done"
        question.save(update_fields=["delivery"])
    return question, False


EMAIL = re.compile(r"[\w.+-]{1,64}@[\w.-]{1,253}\.\w+")
REFERENCE = re.compile(r"\b(?:ticket|booking|reference|ref|order|tracking|sku|invoice|account|card)\b", re.I)
PHONE = re.compile(r"(?<!\w)\+?\d[\d ().-]*")


def contact_key(text: str) -> str:
    text = " ".join(text.split()).replace("‑", "-").replace("‐", "-")
    email = EMAIL.search(text)
    if email:
        return email.group().casefold()
    is_reference = REFERENCE.search(text)
    for match in PHONE.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if match.group().startswith(("+", "00")):
            if 7 <= len(digits.removeprefix("00")) <= 15:
                return digits.removeprefix("00")
        elif not is_reference and 9 <= len(digits) <= 12 and not re.search(r"\d{4}-\d{2}-\d{2}", match.group()):
            return digits
    return ""


def _pass_to_team(question: Message) -> Message:
    chat, session_id = question.chat, question.session_id
    key = contact_key(question.message)
    contact = question.message if key else ""
    reply = request_person(chat, session_id, PersonRequestReason.LIMIT_REACHED, contact=contact)

    # Serialize simultaneous follow-ups so only one notice is posted.
    with transaction.atomic():
        waiting = PersonRequest.objects.select_for_update().filter(chat=chat, session_id=session_id).first()
        if not waiting:  # someone took over
            return question
        if key and key != contact_key(waiting.contact):
            reply = save_contact(chat, session_id, contact, after_commit=True)
            return post_to_customer(chat, session_id, reply, MessageTypeChoices.SYSTEM)
        last = (
            Message.objects.filter(chat=chat, session_id=session_id)
            .exclude(message_type=MessageTypeChoices.HUMAN)
            .order_by("-id").values_list("message", flat=True).first()
        )
        if waiting.contact:
            reply = PERSON_CONTACT_SAVED
        elif last and last.endswith((PERSON_AVAILABLE, PERSON_AWAY)):
            return question
        if last == reply:
            return question
        return post_to_customer(chat, session_id, reply, MessageTypeChoices.SYSTEM)
