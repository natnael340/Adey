import pytest
from langchain_core.messages import AIMessage, HumanMessage
from openai import LengthFinishReasonError
from openai.types.chat import ChatCompletion

from adey_apps.rag.constants import RAG_REFUSAL
from adey_apps.rag.passes import PassResult
from adey_apps.rag.rag_pass import GroundedAnswer, PassageSelection, RagPass
from adey_apps.rag.retrieval import Chunk
from adey_apps.rag.tests.conftest import ScriptedLLM

CHUNKS = [Chunk(id=f"c:faq:{i}", text=t, metadata={"title": "FAQ", "page": None})
          for i, t in enumerate(["Shipping takes 3 days.", "Returns within 30 days.", "We print mugs."])]


def test_run_answers_with_cited_sources(db, chat, mocker):
    mocker.patch("adey_apps.rag.rag_pass.hybrid_search", return_value=CHUNKS)
    llm = ScriptedLLM(PassageSelection(ids=["P1"]),
                      GroundedAnswer(answerable=True, answer="It takes 3 days.", citations=["P1"]))
    result = RagPass(chat, llm=llm).run("how long is shipping?", "s", [])
    assert result == PassResult("It takes 3 days.", [{"title": "FAQ", "page": None}])
    assert result.refused is False


def test_run_refuses_when_nothing_retrieved(db, chat, mocker):
    mocker.patch("adey_apps.rag.rag_pass.hybrid_search", return_value=[])
    llm = ScriptedLLM()
    result = RagPass(chat, llm=llm).run("anything", "s", [])
    assert result.refused and result.answer == RAG_REFUSAL["en"].format(company_name=chat.business_name) and result.sources == []
    assert llm.calls == []


def test_run_refuses_greeting_without_generating(db, chat, mocker):
    mocker.patch("adey_apps.rag.rag_pass.hybrid_search", return_value=CHUNKS)
    llm = ScriptedLLM(PassageSelection(ids=[]))
    result = RagPass(chat, llm=llm).run("hi", "s", [])
    assert result.refused and result.answer == RAG_REFUSAL["en"].format(company_name=chat.business_name)
    assert len(llm.calls) == 1


@pytest.mark.parametrize("answer", [
    pytest.param(GroundedAnswer(answerable=False, answer="", citations=[]), id="not-answerable"),
    pytest.param(GroundedAnswer(answerable=True, answer="Made up.", citations=[]), id="no-citations"),
    pytest.param(GroundedAnswer(answerable=True, answer="Made up.", citations=["P7"]), id="unknown-passage"),
    pytest.param(GroundedAnswer(answerable=True, answer="Right.", citations=["1"]), id="text-number-not-passage-id"),
    pytest.param(GroundedAnswer(answerable=True, answer="  ", citations=["P1"]), id="blank-answer"),
])
def test_run_refuses_invalid_answers(db, chat, mocker, answer):
    mocker.patch("adey_apps.rag.rag_pass.hybrid_search", return_value=CHUNKS)
    result = RagPass(chat, llm=ScriptedLLM(PassageSelection(ids=["P1"]), answer)).run("q", "s", [])
    assert result.refused and result.answer == RAG_REFUSAL["en"].format(company_name=chat.business_name)
    assert result.sources == []


def test_condense_uses_history_only_when_present(db, chat):
    llm = ScriptedLLM("price of the premium plan")
    rag = RagPass(chat, llm=llm)
    assert rag.condense("how much?", []) == "how much?" and llm.calls == []
    assert rag.condense("how much?", [AIMessage("Hello! How can I assist you today?")]) == "how much?"
    assert llm.calls == []
    assert rag.condense("how much?", [HumanMessage("tell me about premium"), AIMessage("Premium is...")]) \
        == "price of the premium plan"


def test_select_drops_bad_ids_and_caps_top_n(db, chat):
    chunks = [Chunk(id=str(i), text=str(i), metadata={}) for i in range(8)]
    llm = ScriptedLLM(PassageSelection(ids=["P3", "P3", "P0", "P99", "4", "P1", "P2", "P4", "P5", "P6"]))
    assert [c.id for c in RagPass(chat, llm=llm).select("q", chunks)] == ["2", "0", "1", "3", "4"]


def test_run_maps_citations_to_selected_passages_in_order(db, chat, mocker):
    chunks = [Chunk(id=str(i), text=t, metadata={"title": t, "page": None}) for i, t in enumerate("ABC", 1)]
    mocker.patch("adey_apps.rag.rag_pass.hybrid_search", return_value=chunks)
    llm = ScriptedLLM(PassageSelection(ids=["P3", "P1"]),
                      GroundedAnswer(answerable=True, answer="x", citations=["P2", "P1", "P2"]))
    result = RagPass(chat, llm=llm).run("q", "s", [])
    assert result.sources == [{"title": "A", "page": None}, {"title": "C", "page": None}]


def test_run_sends_question_passages_and_company_to_model(db, chat, mocker):
    mocker.patch("adey_apps.rag.rag_pass.hybrid_search", return_value=CHUNKS)
    llm = ScriptedLLM(PassageSelection(ids=["P2"]),
                      GroundedAnswer(answerable=True, answer="30 days.", citations=["P1"]))
    RagPass(chat, llm=llm).run("what is the return window?", "s", [])
    select_text, generate_system = (m[0].content for m in llm.calls)
    assert "what is the return window?" in select_text
    assert '<passage id="P1">' in select_text and chat.business_name in select_text
    assert chat.assistant_name in generate_system and chat.business_name in generate_system
    assert "Returns within 30 days." in generate_system
    for messages in llm.calls:
        for m in messages:
            assert not any(p in m.content for p in ("{company_name}", "{passages}", "{question}", "{assistant_name}"))


def test_answer_step_uses_its_own_model(db, chat, settings, mocker):
    settings.RAG_CHAT_MODEL, settings.RAG_ANSWER_MODEL = "cheap-model", "strong-model"
    mocker.patch("adey_apps.rag.rag_pass.ChatOpenAI", side_effect=lambda model, **_: model)
    rag = RagPass(chat)
    assert (rag.fast_llm, rag.answer_llm) == ("cheap-model", "strong-model")


def test_model_compares_the_request_with_the_answer_before_judging():
    assert list(GroundedAnswer.model_fields) == ["answer", "citations", "asked_for", "given", "answerable"]


def test_searches_in_both_languages_and_answers_in_the_customers(db, chat, mocker):
    search = mocker.patch("adey_apps.rag.rag_pass.hybrid_search", side_effect=[CHUNKS[:1], CHUNKS[1:]])
    llm = ScriptedLLM("delivery time", PassageSelection(ids=["P1", "P2"]),
                      GroundedAnswer(answerable=True, answer="3 dni.", citations=["P1"]))
    result = RagPass(chat, llm=llm, language="pl").run("ile trwa dostawa?", "s", [])
    assert result.answer == "3 dni."
    assert [c.args[1] for c in search.call_args_list] == ["delivery time", "ile trwa dostawa?"]
    assert search.call_args.kwargs == {"translated": "delivery time"}
    assert "in English" in llm.calls[0][0].content
    assert "Reply in Polish" in llm.calls[2][0].content
    assert "ile trwa dostawa?" in llm.calls[2][-1].content and "delivery time" in llm.calls[2][-1].content


def test_default_language_searches_once(db, chat, mocker):
    search = mocker.patch("adey_apps.rag.rag_pass.hybrid_search", return_value=[])
    RagPass(chat, llm=ScriptedLLM()).run("how long is shipping?", "s", [])
    search.assert_called_once()


def test_an_answer_that_never_ends_is_refused_in_the_customers_language(db, chat, mocker):
    mocker.patch("adey_apps.rag.rag_pass.hybrid_search", return_value=CHUNKS)
    rag = RagPass(chat, llm=ScriptedLLM("delivery time", PassageSelection(ids=["P1"])), language="pl")
    endless = ChatCompletion(id="1", choices=[], created=0, model="m", object="chat.completion")
    mocker.patch.object(rag, "generate", side_effect=LengthFinishReasonError(completion=endless))
    result = rag.run("ile trwa dostawa?", "s", [])
    assert result == PassResult(RAG_REFUSAL["pl"].format(company_name=chat.business_name), refused=True)


@pytest.mark.parametrize("language, model", [("en", "cheap-model"), ("pl", "strong-model")])
def test_the_strong_model_rewrites_questions_in_another_language(db, chat, settings, mocker, language, model):
    settings.RAG_CHAT_MODEL, settings.RAG_ANSWER_MODEL = "cheap-model", "strong-model"
    mocker.patch("adey_apps.rag.rag_pass.ChatOpenAI", side_effect=lambda model, **_: ScriptedLLM(f"by {model}"))
    history = [HumanMessage("hi"), AIMessage("Hello!")]
    assert RagPass(chat, language=language).condense("ile?", history) == f"by {model}"


def test_answers_are_capped(db, chat, settings):
    settings.RAG_ANSWER_MODEL = "gpt-4o"
    assert RagPass(chat).answer_llm.max_tokens == 1500
