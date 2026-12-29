import logging

from django.db import transaction
from django.utils import timezone

from adey_apps.rag.handoff import is_handed_off, post_to_customer, push_handoff, push_message
from adey_apps.rag.models import HumanHandOff, Message, MessageTypeChoices
from adey_apps.users.models import Subscription
from adey_apps.users.tasks import send_usage_warning

logger = logging.getLogger(__name__)


def receive_question(chat, session_id: str, text: str, username=Message.ANONYMOUS) -> tuple[Message, bool]:
    """Return the saved message and whether the assistant should answer."""
    with transaction.atomic():
        # Serialize requests across the owner's bots, without locking the shared plan.
        subscription = (
            Subscription.objects.select_for_update(of=("self",))
            .select_related("plan", "user")
            .filter(user_id=chat.user_id).first()
        )
        question = Message.objects.create(
            chat=chat, session_id=session_id, message=text, message_type=MessageTypeChoices.HUMAN, username=username
        )
        month_start = timezone.localtime(question.created).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        used = Message.objects.filter(
            chat__user_id=chat.user_id, message_type=MessageTypeChoices.HUMAN, created__gte=month_start
        ).count()
        limit = subscription.plan.max_request_per_month if subscription else 0
        # Deleting a bot can bring the count below a threshold we've already announced.
        warning_field = "limit_reached_key" if used == limit else "usage_warning_key"
        warning_key = f"{month_start:%Y-%m}:{limit}"
        notify = (
            subscription is not None
            and used in (limit * 4 // 5, limit)
            and getattr(subscription, warning_field) != warning_key
        )
        if notify:
            setattr(subscription, warning_field, warning_key)
            subscription.save(update_fields=[warning_field])

        active = is_handed_off(chat, session_id)
        if not active and used > limit:
            HumanHandOff.objects.update_or_create(bot=chat, session_id=session_id, defaults={"is_handoff": True})

    push_message(question)
    if notify:
        try:
            send_usage_warning.delay(subscription.user.email, used, limit)
        except Exception:
            logger.exception("Could not queue monthly usage warning for owner %s", chat.user_id)

    if active:
        return question, False
    if used > limit:
        push_handoff(chat, session_id, True)
        notice = post_to_customer(
            chat, session_id, "Thanks for your message! I've passed it on to our team.", MessageTypeChoices.SYSTEM
        )
        return notice, False
    return question, True
