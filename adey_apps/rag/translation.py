import logging
import re

from django.conf import settings
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from adey_apps.rag.constants import SEARCH_TRANSLATION_PROMPT

logger = logging.getLogger(__name__)

_AMHARIC = re.compile("[\u1200-\u137f]")


def needs_english(text: str) -> bool:
    """The embedding model barely understands Amharic, so its meaning is searched in English."""
    return bool(_AMHARIC.search(text))


def to_english(texts: list[str]) -> list[str]:
    # the stronger model: the small one gets Amharic wrong too often to find the passage
    llm = ChatOpenAI(model=settings.RAG_ANSWER_MODEL, temperature=0)
    prompts = [[SystemMessage(SEARCH_TRANSLATION_PROMPT), HumanMessage(text)] for text in texts]
    replies = llm.batch(prompts, config={"max_concurrency": 16})
    return [reply.content.strip() or text for reply, text in zip(replies, texts)]


def question_in_english(question: str) -> str:
    try:
        return to_english([question])[0]
    except Exception:
        logger.exception("could not translate a question for search")
        return question
