import hashlib

from adey_apps.rag.models import Chat, HumanHandOff


def is_handed_off(chat: Chat, session_id: str) -> bool:
    return HumanHandOff.objects.filter(bot=chat, session_id=session_id, is_handoff=True).exists()


def conversation_group(chat: Chat, session_id: str) -> str:
    # session_id comes from a cookie, so it may be too long or contain characters group names don't allow
    return f"conversation.{chat.pk}.{hashlib.sha256(session_id.encode()).hexdigest()}"
