import hashlib
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from adey_apps.rag.models import Chat, HumanHandOff, Message, MessageTypeChoices
from adey_apps.rag.serializers import SessionMessageSerializer

logger = logging.getLogger(__name__)


def is_handed_off(chat: Chat, session_id: str) -> bool:
    return HumanHandOff.objects.filter(bot=chat, session_id=session_id, is_handoff=True).exists()


def conversation_group(chat: Chat, session_id: str) -> str:
    # session_id comes from a cookie, so it may be too long or contain characters group names don't allow
    return f"conversation.{chat.pk}.{hashlib.sha256(session_id.encode()).hexdigest()}"


def agent_group(chat: Chat, session_id: str) -> str:
    return conversation_group(chat, session_id) + ".agent"


def save_message(chat: Chat, session_id: str, text: str, message_type: str) -> Message:
    message = Message.objects.create(chat=chat, session_id=session_id, message=text, message_type=message_type)
    _push(agent_group(chat, session_id), {
        "type": "message",
        "bot_slug": chat.slug,
        "session_id": session_id,
        "message": dict(SessionMessageSerializer(message).data),
    })
    return message


def push_handoff(chat: Chat, session_id: str, is_handoff: bool) -> None:
    _push(agent_group(chat, session_id), {
        "type": "handoff",
        "bot_slug": chat.slug,
        "session_id": session_id,
        "is_handoff": is_handoff,
    })


def post_to_customer(chat: Chat, session_id: str, text: str, message_type: str) -> Message:
    message = save_message(chat, session_id, text, message_type)
    _push(conversation_group(chat, session_id), {
        "type": "message",
        # released widgets only know AI and HUMAN; `sender` carries the real type
        "message_type": MessageTypeChoices.AI.value,
        "sender": str(message_type),
        "message": text,
    })
    return message


def _push(group: str, frame: dict) -> None:
    try:
        async_to_sync(get_channel_layer().group_send)(group, {"type": "conversation.message", "frame": frame})
    except Exception:
        # the message is already saved and shows on the next load; failing here would make the agent send it twice
        logger.exception("could not push to %s", group)
