import logging
from dataclasses import dataclass, replace
from typing import Literal

from django.conf import settings
from langchain_core.messages import BaseMessage, HumanMessage
from typesafe_sdk import Choice, RetryPolicy, TypeSafeClient

from adey_apps.rag.constants import (
    ANGRY_CRITERIA,
    CONTACT_DETAILS_CRITERIA,
    CONVERSATION_ROUTE_CRITERIA,
    HUMAN_REQUEST_CRITERIA,
    KNOWLEDGE_ROUTE_CRITERIA,
    LANGUAGE_CRITERIA,
    LANGUAGE_INSTRUCTIONS,
    LANGUAGE_NAMES,
    LANGUAGE_UNCLEAR_CRITERIA,
    ROUTER_INSTRUCTIONS,
)
from adey_apps.rag.conversation_pass import ConversationPass
from adey_apps.rag.models import Chat, Message, MessageTypeChoices, PersonRequest
from adey_apps.rag.passes import PassResult
from adey_apps.rag.person_request import open_request, recently_alerted, request_person, save_contact
from adey_apps.rag.rag_pass import RagPass
from adey_apps.rag.skills.base import Skill, enabled_skills
from adey_apps.rag.tool_pass import ToolPass

logger = logging.getLogger(__name__)

KNOWLEDGE = "knowledge"
CONVERSATION = "conversation"
HUMAN_REQUEST = "human_request"
ANGRY = "angry"
CONTACT_DETAILS = "contact_details"
JEV_TIMEOUT_SECONDS = 2.0


@dataclass(frozen=True)
class Route:
    name: Literal["knowledge", "tools", "conversation", "human_request", "angry", "contact_details"]
    reason: str
    language: str = ""  # blank when unclear


def route(
    chat: Chat,
    question: str,
    history: list[BaseMessage],
    skills: list[Skill],
    request: PersonRequest | None = None,
) -> Route:
    criteria = {
        KNOWLEDGE: KNOWLEDGE_ROUTE_CRITERIA.format(
            company_name=chat.business_name, business_description=chat.business_description
        ),
        CONVERSATION: CONVERSATION_ROUTE_CRITERIA.format(company_name=chat.business_name),
        HUMAN_REQUEST: HUMAN_REQUEST_CRITERIA,
        **{s.key: s.description for s in skills},
    }
    if request:
        criteria[CONTACT_DETAILS] = CONTACT_DETAILS_CRITERIA
    if not recently_alerted(request):
        criteria[ANGRY] = ANGRY_CRITERIA
    questions = {"route": Choice(instructions=ROUTER_INSTRUCTIONS, criteria=criteria)}
    if len(chat.languages) > 1:
        languages = {code: LANGUAGE_CRITERIA.format(language=LANGUAGE_NAMES[code]) for code in chat.languages}
        questions["language"] = Choice(
            instructions=LANGUAGE_INSTRUCTIONS, criteria={**languages, "unclear": LANGUAGE_UNCLEAR_CRITERIA}
        )
    turns = [f"{'Customer' if isinstance(m, HumanMessage) else 'Assistant'}: {m.content}" for m in history]
    state = "\n".join([*turns, f"Customer: {question}"])
    try:
        # Retries are off so a slow Jev falls back to RAG within the timeout instead of stalling the reply.
        client = TypeSafeClient(model=settings.JEV_MODEL, timeout=JEV_TIMEOUT_SECONDS, retry=RetryPolicy(max_retries=0))
        response = client.system_one(state=state, questions=questions)
        answer = response.answers["route"]
        spoken = response.answers["language"] if "language" in questions else None
    except Exception:
        logger.exception("router jev call failed chat=%s", chat.pk)
        return Route(KNOWLEDGE, "router_error")
    language = ""
    if spoken and spoken.choice in chat.languages and spoken.confidence >= settings.ROUTER_MIN_CONFIDENCE:
        language = spoken.choice
    return replace(_choose(answer), language=language)


def _choose(answer) -> Route:
    if answer.choice == KNOWLEDGE:
        return Route(KNOWLEDGE, f"chosen:{KNOWLEDGE}")
    if answer.choice in (HUMAN_REQUEST, CONTACT_DETAILS):  # missing one is worse than a false alarm
        return Route(answer.choice, f"chosen:{answer.choice}")
    if answer.confidence < settings.ROUTER_MIN_CONFIDENCE:
        return Route(KNOWLEDGE, f"low_confidence:{answer.choice}:{answer.confidence:.2f}")
    if answer.choice in (ANGRY, CONVERSATION):
        return Route(answer.choice, f"chosen:{answer.choice}")
    return Route("tools", f"chosen:{answer.choice}")


class RouterPass:
    def __init__(self, chat: Chat):
        self.chat = chat

    def run(self, question: str, session_id: str, history: list[BaseMessage]) -> PassResult:
        skills = enabled_skills(self.chat, session_id)
        decision = route(self.chat, question, history, skills, open_request(self.chat, session_id))
        if decision.language:
            # now, not with the answer: the apology for a failed answer needs it too
            asked = Message.objects.filter(
                chat=self.chat, session_id=session_id, message_type=MessageTypeChoices.HUMAN
            ).order_by("-id")[:1]
            Message.objects.filter(pk__in=asked.values("pk")).update(language=decision.language)
        language = decision.language or self.chat.session_language(session_id)
        logger.info("router chat=%s route=%s reason=%s language=%s",
                    self.chat.pk, decision.name, decision.reason, language)
        if decision.name in (HUMAN_REQUEST, ANGRY):
            result = PassResult(request_person(self.chat, session_id, decision.name, language=language))
        elif decision.name == CONTACT_DETAILS:
            result = PassResult(save_contact(self.chat, session_id, question, language=language))
        elif decision.name == "tools":
            result = ToolPass(self.chat, skills, language=language).run(question, session_id, history)
        elif decision.name == CONVERSATION:
            result = ConversationPass(self.chat, language=language).run(question, session_id, history)
        else:
            result = RagPass(self.chat, language=language).run(question, session_id, history)
            if result.refused:
                result = ConversationPass(self.chat, unanswered=True, language=language).run(
                    question, session_id, history
                )
        return replace(result, route=decision.name, language=decision.language)
