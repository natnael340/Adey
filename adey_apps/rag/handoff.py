import asyncio
import hashlib
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from adey_apps.rag.models import Chat, HumanHandOff, Message, MessageTypeChoices
from adey_apps.rag.serializers import SessionMessageSerializer

logger = logging.getLogger(__name__)

CHANNEL_TIMEOUT = 2
# Set by adey.asgi. Sync middleware gives each HTTP request a loop of its own, and channels-rabbitmq only works on one.
# shortcut: Celery and management commands have no server loop, so pushing from them needs a fix first.
server_loop: asyncio.AbstractEventLoop | None = None
_pending: set[asyncio.Task] = set()  # asyncio only keeps weak references to running tasks


def is_handed_off(chat: Chat, session_id: str) -> bool:
    return HumanHandOff.objects.filter(bot=chat, session_id=session_id, is_handoff=True).exists()


def conversation_group(chat: Chat, session_id: str) -> str:
    # session_id comes from a cookie, so it may be too long or contain characters group names don't allow
    return f"conversation.{chat.pk}.{hashlib.sha256(session_id.encode()).hexdigest()}"


def agent_group(chat: Chat, session_id: str) -> str:
    return conversation_group(chat, session_id) + ".agent"


def member_group(member_id: int) -> str:
    return f"member.{member_id}"


def save_message(chat: Chat, session_id: str, text: str, message_type: str, **extra) -> Message:
    message = Message.objects.create(chat=chat, session_id=session_id, message=text, message_type=message_type, **extra)
    push_message(message)
    return message


def push_message(message: Message) -> None:
    chat, session_id = message.chat, message.session_id
    _push(agent_group(chat, session_id), {
        "type": "message",
        "bot_slug": chat.slug,
        "session_id": session_id,
        "message": dict(SessionMessageSerializer(message).data),
    })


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
        "id": message.id,
        "message": text,
    })
    return message


def disconnect_member(member_id: int) -> None:
    _send(member_group(member_id), {"type": "access.removed"})


def _push(group: str, frame: dict) -> None:
    _send(group, {"type": "conversation.message", "frame": frame})


def _send(group: str, event: dict) -> None:
    args = ("group_send", group, event)
    if server_loop and server_loop.is_running():
        asyncio.run_coroutine_threadsafe(channel_call(*args), server_loop).result()
    else:
        async_to_sync(channel_call)(*args)


async def channel_call(method: str, *args) -> bool:
    """
    Calls the channel layer without letting an unreachable broker block a chat. Returns False if it did not finish.

    channels-rabbitmq waits for the broker instead of raising. A late call is left running, not cancelled:
    cancelling it breaks the layer for the rest of the process.
    """
    try:
        task = asyncio.ensure_future(getattr(get_channel_layer(), method)(*args))
        _pending.add(task)
        task.add_done_callback(_pending.discard)
        done, _ = await asyncio.wait({task}, timeout=CHANNEL_TIMEOUT)
        if done:
            task.result()
            return True
        logger.error("channel layer did not finish %s in %ss", method, CHANNEL_TIMEOUT)
    except Exception:
        logger.exception("channel layer failed on %s", method)
    return False
