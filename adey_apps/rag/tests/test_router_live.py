"""Calls the real Jev model: RUN_LIVE_JEV=1 TYPESAFE_API_KEY=... pytest adey_apps/rag/tests/test_router_live.py"""
import os

import pytest
from django.utils.timezone import now
from langchain_core.messages import AIMessage, HumanMessage

from adey_apps.rag.models import PersonRequest
from adey_apps.rag.router import route
from adey_apps.rag.skills.clock import ClockNow

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(os.environ.get("RUN_LIVE_JEV") != "1", reason="needs RUN_LIVE_JEV=1 and a real TYPESAFE_API_KEY"),
]


@pytest.mark.parametrize("message, is_waiting, expected", [
    ("Can I talk to a real person?", False, "human_request"),
    ("Chcę porozmawiać z człowiekiem", False, "human_request"),
    ("ሰው ማናገር እፈልጋለሁ", False, "human_request"),
    ("This is useless, you people are a joke. I'm cancelling.", False, "angry"),
    ("call me on 0911 223344 after 5", True, "contact_details"),
    ("sam@example.com", True, "contact_details"),
    ("How many people work at your company?", False, "knowledge"),
    ("My order number is 10482213", True, "knowledge"),
])
def test_real_model_picks_the_route(chat_factory, message, is_waiting, expected):
    chat = chat_factory(business_name="Print Avenue", business_description="Print on demand t-shirts and posters")
    request = PersonRequest(chat=chat, session_id="s", reason="human_request", alerted_at=now()) if is_waiting else None
    decision = route(chat, message, [], [ClockNow(chat=chat, session_id="s", config=None)], request)
    assert decision.name == expected, decision.reason


POLISH_TURN = [HumanMessage("Ile trwa dostawa?"), AIMessage("Dostawa trwa 1-2 dni robocze.")]


@pytest.mark.parametrize("message, history, expected", [
    ("Ile kosztuje dostawa do Niemiec?", [], "pl"),
    ("ile kosztuje wysylka", [], "pl"),
    ("ወደ ጀርመን ማድረስ ስንት ነው?", [], "am"),
    ("How much is delivery to Germany?", POLISH_TURN, "en"),
    ("ok", POLISH_TURN, ""),
])
def test_real_model_picks_the_language(chat_factory, message, history, expected):
    chat = chat_factory(
        business_name="Print Avenue", business_description="Print on demand t-shirts and posters",
        reply_languages=["pl", "am"],
    )
    decision = route(chat, message, history, [])
    assert decision.language == expected, decision.reason
