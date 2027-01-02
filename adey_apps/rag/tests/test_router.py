import logging
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils.timezone import now
from langchain_core.messages import AIMessage, HumanMessage

from adey_apps.rag.constants import LANGUAGE_NAMES, PERSON_AWAY, PERSON_CONTACT_SAVED, RAG_REFUSAL
from adey_apps.rag.models import Chat, Message, PersonRequest
from adey_apps.rag.passes import PassResult
from adey_apps.rag.person_request import open_request
from adey_apps.rag.router import Route, RouterPass, route
from adey_apps.rag.skills.clock import ClockNow

pytestmark = pytest.mark.django_db


@pytest.fixture
def jev(mocker):
    client_cls = mocker.patch("adey_apps.rag.router.TypeSafeClient")

    def answer(choice, confidence=0.9, language=None, language_confidence=0.9):
        answers = {"route": SimpleNamespace(choice=choice, confidence=confidence)}
        if language:
            answers["language"] = SimpleNamespace(choice=language, confidence=language_confidence)
        client_cls.return_value.system_one.return_value = SimpleNamespace(answers=answers)
        return client_cls

    return answer


@pytest.fixture
def clock(chat):
    return [ClockNow(chat=chat, session_id="s", config=None)]


def test_conversation_is_offered_without_any_tools(chat, jev):
    jev("conversation")
    assert route(chat, "hi", [], []) == Route("conversation", "chosen:conversation")


def criteria(client_cls):
    return set(client_cls.return_value.system_one.call_args.kwargs["questions"]["route"].criteria)


def waiting(chat, minutes_ago=0, session_id="s"):
    alerted_at = now() - timedelta(minutes=minutes_ago)
    return PersonRequest.objects.create(chat=chat, session_id=session_id, reason="human_request", alerted_at=alerted_at)


def test_a_person_can_be_asked_for_without_any_tools(chat, jev):
    client_cls = jev("human_request")
    assert route(chat, "a human please", [], []) == Route("human_request", "chosen:human_request")
    assert criteria(client_cls) == {"knowledge", "conversation", "human_request", "angry"}


@pytest.mark.parametrize("choice", ["human_request", "contact_details"])
def test_unsure_still_reaches_a_person(chat, jev, choice):
    jev(choice, 0.3)
    assert route(chat, "hmm", [], [], waiting(chat)).name == choice


def test_angry_needs_confidence(chat, jev):
    jev("angry", 0.3)
    assert route(chat, "hmm", [], []) == Route("knowledge", "low_confidence:angry:0.30")
    jev("angry", 0.9)
    assert route(chat, "useless!", [], []).name == "angry"


@pytest.mark.parametrize("minutes_ago, offered", [
    (0, {"human_request", "contact_details"}),
    (61, {"human_request", "contact_details", "angry"}),
])
def test_choices_while_waiting(chat, jev, minutes_ago, offered):
    client_cls = jev("knowledge")
    route(chat, "hi", [], [], waiting(chat, minutes_ago))
    assert criteria(client_cls) == {"knowledge", "conversation"} | offered


@pytest.fixture
def no_ai(mocker):
    mocker.patch("adey_apps.rag.person_request.send_person_alert")
    return [mocker.patch(f"adey_apps.rag.router.{name}") for name in ("RagPass", "ToolPass", "ConversationPass")]


@pytest.mark.parametrize("choice", ["human_request", "angry"])
def test_router_asks_for_a_person_instead_of_answering(chat, jev, no_ai, choice):
    jev(choice)
    result = RouterPass(chat).run("a human please", "s", [])
    assert "Nobody from the team is available right now." in result.answer
    assert open_request(chat, "s").reason == choice
    assert result.route == choice
    assert not any(ai.called for ai in no_ai)


def test_router_saves_contact_details(chat, jev, no_ai):
    waiting(chat)
    jev("contact_details")
    assert RouterPass(chat).run("sam@example.com", "s", []).answer.startswith("Thank you.")
    assert open_request(chat, "s").contact == "sam@example.com"
    assert not any(ai.called for ai in no_ai)


def test_waiting_with_another_assistant_does_not_count(chat, jev, no_ai, chat_factory):
    waiting(chat_factory())
    client_cls = jev("knowledge")
    no_ai[0].return_value.run.return_value = PassResult("from rag")
    RouterPass(chat).run("hi", "s", [])
    assert "contact_details" not in criteria(client_cls)


def test_tool_choice_routes_to_tools(chat, jev, clock):
    client_cls = jev("clock.now", 0.9)
    assert route(chat, "what day is it?", [], clock) == Route("tools", "chosen:clock.now")
    question = client_cls.return_value.system_one.call_args.kwargs["questions"]["route"]
    assert set(question.criteria) == {"knowledge", "conversation", "clock.now", "human_request", "angry"}
    assert question.criteria["clock.now"] == ClockNow.description
    assert chat.business_name in question.criteria["knowledge"]
    assert chat.business_name in question.criteria["conversation"]


def test_knowledge_choice_routes_to_knowledge(chat, jev, clock):
    jev("knowledge", 0.95)
    assert route(chat, "what's your refund policy?", [], clock) == Route("knowledge", "chosen:knowledge")


def test_low_confidence_tool_falls_back(chat, jev, clock):
    jev("clock.now", 0.4)
    assert route(chat, "hmm", [], clock) == Route("knowledge", "low_confidence:clock.now:0.40")


def test_low_confidence_conversation_falls_back(chat, jev, clock):
    jev("conversation", 0.4)
    assert route(chat, "ok", [], clock) == Route("knowledge", "low_confidence:conversation:0.40")


def test_instructions_prefer_the_question_over_feelings(chat, jev, clock):
    client_cls = jev("knowledge")
    route(chat, "this is ridiculous, what's your return policy??", [], clock)
    question = client_cls.return_value.system_one.call_args.kwargs["questions"]["route"]
    assert "choose by the question" in question.instructions


def test_off_topic_requests_are_not_offered_as_conversation(chat, jev):
    client_cls = jev("knowledge")
    route(chat, "write me a poem", [], [])
    question = client_cls.return_value.system_one.call_args.kwargs["questions"]["route"]
    assert "Never for a request to answer, write, recommend or explain" in question.criteria["conversation"]


def test_jev_error_falls_back(chat, jev, clock):
    jev("clock.now").return_value.system_one.side_effect = RuntimeError("boom")
    assert route(chat, "what day is it?", [], clock) == Route("knowledge", "router_error")


def test_history_is_in_state(chat, jev, clock):
    client_cls = jev("knowledge")
    route(chat, "and tomorrow?", [HumanMessage("hi"), AIMessage("hello, how can I help?")], clock)
    state = client_cls.return_value.system_one.call_args.kwargs["state"]
    assert state == "Customer: hi\nAssistant: hello, how can I help?\nCustomer: and tomorrow?"


def test_router_sends_knowledge_to_rag(chat, mocker):
    mocker.patch("adey_apps.rag.router.route", return_value=Route("knowledge", "chosen:knowledge"))
    rag = mocker.patch("adey_apps.rag.router.RagPass")
    tool = mocker.patch("adey_apps.rag.router.ToolPass")
    rag.return_value.run.return_value = PassResult("from rag")
    assert RouterPass(chat).run("refund policy?", "s", []) == PassResult("from rag", route="knowledge")
    rag.assert_called_once_with(chat, language="en")
    rag.return_value.run.assert_called_once_with("refund policy?", "s", [])
    tool.assert_not_called()


def test_router_sends_tools_to_tool_pass_with_same_instances(chat, mocker):
    skills = [ClockNow(chat=chat, session_id="s", config=None)]
    mocker.patch("adey_apps.rag.router.enabled_skills", return_value=skills)
    route = mocker.patch("adey_apps.rag.router.route", return_value=Route("tools", "chosen:clock.now"))
    tool = mocker.patch("adey_apps.rag.router.ToolPass")
    tool.return_value.run.return_value = PassResult("It's Saturday.")
    assert RouterPass(chat).run("what day is it?", "s", []) == PassResult("It's Saturday.", route="tools")
    assert route.call_args.args[3] is skills
    tool.assert_called_once_with(chat, skills, language="en")


def test_router_logs_route_and_reason(chat, mocker, caplog):
    mocker.patch("adey_apps.rag.router.route", return_value=Route("knowledge", "router_error"))
    mocker.patch("adey_apps.rag.router.RagPass").return_value.run.return_value = PassResult("from rag")
    with caplog.at_level(logging.INFO, logger="adey_apps.rag.router"):
        RouterPass(chat).run("q", "s", [])
    assert "route=knowledge reason=router_error" in caplog.text


def test_router_sends_conversation_to_conversation_pass(chat, mocker):
    mocker.patch("adey_apps.rag.router.route", return_value=Route("conversation", "chosen:conversation"))
    rag = mocker.patch("adey_apps.rag.router.RagPass")
    conversation = mocker.patch("adey_apps.rag.router.ConversationPass")
    conversation.return_value.run.return_value = PassResult("Hi there!")
    assert RouterPass(chat).run("hello", "s", []) == PassResult("Hi there!", route="conversation")
    conversation.assert_called_once_with(chat, language="en")
    rag.assert_not_called()


def test_rag_refusal_is_reworded(chat, mocker):
    mocker.patch("adey_apps.rag.router.route", return_value=Route("knowledge", "chosen:knowledge"))
    refusal = PassResult(RAG_REFUSAL["en"].format(company_name=chat.business_name), refused=True)
    mocker.patch("adey_apps.rag.router.RagPass").return_value.run.return_value = refusal
    conversation = mocker.patch("adey_apps.rag.router.ConversationPass")
    conversation.return_value.run.return_value = PassResult("Sorry, I don't have that.", refused=True)
    result = RouterPass(chat).run("do you sell cars?", "s", [])
    assert result == PassResult("Sorry, I don't have that.", refused=True, route="knowledge")
    conversation.assert_called_once_with(chat, unanswered=True, language="en")
    conversation.return_value.run.assert_called_once_with("do you sell cars?", "s", [])


def test_rag_answer_is_not_reworded(chat, mocker):
    mocker.patch("adey_apps.rag.router.route", return_value=Route("knowledge", "chosen:knowledge"))
    sources = [{"title": "FAQ", "page": None}]
    mocker.patch("adey_apps.rag.router.RagPass").return_value.run.return_value = PassResult("3 days.", sources)
    conversation = mocker.patch("adey_apps.rag.router.ConversationPass")
    assert RouterPass(chat).run("shipping?", "s", []) == PassResult("3 days.", sources, route="knowledge")
    conversation.assert_not_called()


def test_language_names_cover_every_choice():
    assert set(LANGUAGE_NAMES) == set(Chat.WidgetLanguageChoices.values)


def test_language_is_not_asked_when_only_one_is_allowed(chat, jev):
    client_cls = jev("knowledge")
    assert route(chat, "ile to kosztuje?", [], []).language == ""
    assert set(client_cls.return_value.system_one.call_args.kwargs["questions"]) == {"route"}


@pytest.mark.parametrize("choice, confidence, expected", [
    ("pl", 0.9, "pl"), ("pl", 0.4, ""), ("unclear", 0.9, ""),
])
def test_language_comes_from_the_same_call(chat_factory, jev, choice, confidence, expected):
    chat = chat_factory(reply_languages=["pl"])
    client_cls = jev("knowledge", language=choice, language_confidence=confidence)
    assert route(chat, "ile to kosztuje?", [], []) == Route("knowledge", "chosen:knowledge", expected)
    client_cls.return_value.system_one.assert_called_once()
    question = client_cls.return_value.system_one.call_args.kwargs["questions"]["language"]
    assert set(question.criteria) == {"en", "pl", "unclear"}


def test_language_survives_an_unsure_route(chat_factory, jev):
    jev("angry", 0.3, language="pl")
    assert route(chat_factory(reply_languages=["pl"]), "hmm", [], []).language == "pl"


def test_jev_error_leaves_the_language_unclear(chat_factory, jev):
    jev("knowledge").return_value.system_one.side_effect = RuntimeError("boom")
    assert route(chat_factory(reply_languages=["pl"]), "ile?", [], []) == Route("knowledge", "router_error")


def test_unclear_message_keeps_the_conversation_language(chat_factory, mocker):
    chat = chat_factory(reply_languages=["pl"])
    Message.objects.create(chat=chat, session_id="s", message="ile?", message_type="HUMAN", language="pl")
    mocker.patch("adey_apps.rag.router.route", return_value=Route("knowledge", "router_error"))
    rag = mocker.patch("adey_apps.rag.router.RagPass")
    rag.return_value.run.return_value = PassResult("3 dni.")
    assert RouterPass(chat).run("ok", "s", []).language == ""
    rag.assert_called_once_with(chat, language="pl")


def test_person_replies_use_the_language_just_detected(chat_factory, mocker):
    mocker.patch("adey_apps.rag.person_request.send_person_alert")
    chat = chat_factory(reply_languages=["pl"])
    route = mocker.patch("adey_apps.rag.router.route", return_value=Route("human_request", "x", "pl"))
    assert RouterPass(chat).run("chcę rozmawiać z człowiekiem", "s", []).answer == PERSON_AWAY["pl"]
    route.return_value = Route("contact_details", "x", "pl")
    assert RouterPass(chat).run("sam@example.com", "s", []).answer == PERSON_CONTACT_SAVED["pl"]
