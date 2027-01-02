from dataclasses import dataclass, field
from typing import TypedDict

from django.conf import settings
from django.db.models import F
from django.utils.module_loading import import_string
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from adey_apps.rag.models import Chat, Message, MessageTypeChoices

HISTORY_TURNS = 3


class Source(TypedDict):
    title: str
    page: int | None


@dataclass(frozen=True)
class PassResult:
    answer: str
    sources: list[Source] = field(default_factory=list)
    refused: bool = False
    route: str = ""
    language: str = ""  # detected in the question, blank when unclear


def recent_history(
    chat: Chat, session_id: str, turns: int = HISTORY_TURNS, before_id: int | None = None
) -> list[BaseMessage]:
    messages = Message.objects.filter(chat=chat, session_id=session_id).exclude(message_type=MessageTypeChoices.SYSTEM)
    # Answers have no per-file provenance. Keep customer questions across bot edits.
    messages = messages.exclude(message_type=MessageTypeChoices.AI, created__lte=F("chat__updated"))
    if before_id is not None:
        messages = messages.filter(id__lt=before_id)
    rows = messages.order_by("-id")[: 2 * turns]
    return [
        (HumanMessage if row.message_type == MessageTypeChoices.HUMAN else AIMessage)(content=row.message)
        for row in reversed(rows)
    ]


def answer(chat: Chat, session_id: str, question: str, before_id: int | None = None) -> PassResult:
    history = recent_history(chat, session_id, before_id=before_id)
    return import_string(settings.AGENT_PASSES[settings.AGENT_DEFAULT_PASS])(chat).run(question, session_id, history)

