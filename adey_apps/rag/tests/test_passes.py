from langchain_core.messages import AIMessage, HumanMessage

from adey_apps.rag.models import ChatSkill, Message, MessageTypeChoices
from adey_apps.rag.passes import PassResult, answer, recent_history
from adey_apps.rag.rag_pass import RagPass


class EchoPass:
    def __init__(self, chat):
        self.chat = chat

    def run(self, question, session_id, history):
        return PassResult(answer=f"{question}|{len(history)}", sources=[{"title": "T", "page": None}])


def test_recent_history_returns_last_turns_oldest_first(db, chat):
    for i in range(8):
        Message.objects.create(chat=chat, session_id="s", message=f"m{i}",
                               message_type=MessageTypeChoices.HUMAN if i % 2 else MessageTypeChoices.AI)
    history = recent_history(chat, "s", turns=2)
    assert [m.content for m in history] == ["m4", "m5", "m6", "m7"]
    assert isinstance(history[1], HumanMessage) and isinstance(history[0], AIMessage)


def test_answer_runs_the_routed_pass(db, chat, settings):
    settings.AGENT_PASSES = {"echo": "adey_apps.rag.tests.test_passes.EchoPass"}
    settings.AGENT_DEFAULT_PASS = "echo"
    assert answer(chat, "s", "hello") == PassResult("hello|0", [{"title": "T", "page": None}])


def test_answer_defaults_to_router(db, chat, mocker):
    ChatSkill.objects.create(chat=chat, key="clock.now", is_active=False)
    run = mocker.patch.object(RagPass, "run", return_value=PassResult("from rag"))
    assert answer(chat, "s", "refund policy?") == PassResult("from rag")
    run.assert_called_once_with("refund policy?", "s", [])


def test_recent_history_skips_notices_and_the_current_question(db, chat):
    def add(text, kind):
        return Message.objects.create(chat=chat, session_id="s", message=text, message_type=kind)

    add("from a person", MessageTypeChoices.AGENT)
    add("joined", MessageTypeChoices.SYSTEM)
    question = add("current question", MessageTypeChoices.HUMAN)
    history = recent_history(chat, "s", before_id=question.id)
    assert [m.content for m in history] == ["from a person"]
    assert isinstance(history[0], AIMessage)
