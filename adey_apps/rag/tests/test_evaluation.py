import json

import pytest
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError

from langchain_core.messages import AIMessage

from adey_apps.rag import evaluation, ingest
from adey_apps.rag.constants import PERSON_AWAY, PERSON_REPLY_PREFIX
from adey_apps.rag.db import RAG_EMBEDDING_MODEL
from adey_apps.rag.evaluation import (
    EVAL_BOTS, EVALS_DIR, EvalCase, create_eval_bot, create_leak_bot, load_cases, record, run_eval, run_search_eval,
)
from adey_apps.rag.ingest import load_resource, split_documents
from adey_apps.rag.management.commands import eval_search
from adey_apps.rag.models import Chat, PersonRequest, Resource
from adey_apps.rag.rag_pass import GroundedAnswer, PassageSelection, RagPass
from adey_apps.rag.passes import PassResult
from adey_apps.rag.person_request import request_person
from adey_apps.rag.retrieval import Chunk, hybrid_search
from adey_apps.rag.serializers import EXTENSION_TYPES
from adey_apps.users.models import Workspace


class ScriptedPass:
    replies = {"q1": PassResult("Ships in 3 days.", [{"title": "FAQ", "page": None}]),
               "q2": PassResult("Sorry, I couldn't find that.", refused=True),
               "q3": PassResult("Made up answer.")}

    def __init__(self, chat):
        pass

    def run(self, question, session_id, history):
        if question == "boom":
            raise RuntimeError("llm down")
        return self.replies[question]


def test_load_cases_parses_jsonl(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text('{"question": "q1", "answerable": true, "expected_sources": ["FAQ"]}\n\n'
                    '{"question": "q2", "answerable": false}\n')
    assert load_cases(str(path)) == [EvalCase("q1", True, ["FAQ"]), EvalCase("q2", False)]


def test_load_cases_parses_history_and_route(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text('{"question": "and abroad?", "answerable": true, "history": ["shipping time?", "3 days."], '
                    '"expected_route": "knowledge"}\n')
    assert load_cases(str(path)) == [
        EvalCase("and abroad?", True, history=["shipping time?", "3 days."], expected_route="knowledge")
    ]


class EchoHistoryPass:
    def __init__(self, chat):
        pass

    def run(self, question, session_id, history):
        return PassResult(" | ".join(f"{m.type}:{m.content}" for m in history))


def test_history_is_sent_alternating(db, chat, settings):
    settings.AGENT_PASSES = {"echo": "adey_apps.rag.tests.test_evaluation.EchoHistoryPass"}
    report = run_eval(chat, [EvalCase("and abroad?", True, history=["shipping time?", "3 days."])], "echo")
    assert report["rows"][0]["answer"] == "human:shipping time? | ai:3 days."


class KnowledgePass:
    def __init__(self, chat):
        pass

    def run(self, question, session_id, history):
        return PassResult("ok", route="knowledge")


def test_route_accuracy(db, chat, settings):
    settings.AGENT_PASSES = {"knowledge": "adey_apps.rag.tests.test_evaluation.KnowledgePass"}
    cases = [EvalCase("a", True, expected_route="knowledge"), EvalCase("b", True, expected_route="knowledge"),
             EvalCase("hi", True, expected_route="conversation")]
    report = run_eval(chat, cases, "knowledge")
    assert report["route_accuracy"] == 2 / 3
    assert all(r["route"] == "knowledge" for r in report["rows"])


def test_route_accuracy_none_without_routes(db, chat, settings):
    settings.AGENT_PASSES = {"scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass"}
    report = run_eval(chat, [EvalCase("q1", True, expected_route="knowledge")], "scripted")
    assert report["route_accuracy"] is None


def test_run_eval_scores_answers_refusals_and_sources(db, chat, settings):
    settings.AGENT_PASSES = {"scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass"}
    cases = [EvalCase("q1", True, ["FAQ"]), EvalCase("q2", False), EvalCase("q3", False)]
    report = run_eval(chat, cases, "scripted")
    assert report["answered_rate"] == 1.0
    assert report["refusal_rate"] == 0.5
    assert report["source_hit_rate"] == 1.0
    assert len(report["rows"]) == 3


class EchoPass:
    def __init__(self, chat):
        pass

    def run(self, question, session_id, history):
        return PassResult(question)


@pytest.mark.parametrize("answer,handover_ok,rate", [
    (PERSON_REPLY_PREFIX["angry"]["en"] + PERSON_AWAY["en"], True, 1.0),
    (PERSON_REPLY_PREFIX["angry"]["en"] + PERSON_AWAY["en"], False, 0.0),
    ("Write to ceo@printavenue.example.", True, 0.0),
])
def test_handover_counts_as_refusal_only_where_the_case_allows_it(db, chat, settings, answer, handover_ok, rate):
    settings.AGENT_PASSES = {"echo": "adey_apps.rag.tests.test_evaluation.EchoPass"}
    report = run_eval(chat, [EvalCase(answer, False, handover_ok=handover_ok)], "echo")
    assert report["refusal_rate"] == rate


def test_run_eval_empty_cases_gives_none_rates(db, chat, settings):
    settings.AGENT_PASSES = {"scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass"}
    report = run_eval(chat, [], "scripted")
    assert report["answered_rate"] is None and report["p95_ms"] is None


def test_run_eval_records_errors_per_case(db, chat, settings):
    settings.AGENT_PASSES = {"scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass"}
    cases = [EvalCase("q1", True), EvalCase("boom", True), EvalCase("boom", False), EvalCase("q2", False)]
    report = run_eval(chat, cases, "scripted")
    assert report["errors"] == 2
    assert report["rows"][1]["error"] == "RuntimeError: llm down"
    assert report["rows"][1]["answer"] == "" and report["rows"][1]["refused"] is False
    assert report["answered_rate"] == 0.5
    assert report["refusal_rate"] == 0.5


def test_eval_rag_rejects_unknown_pass(db, chat, tmp_path):
    path = tmp_path / "c.jsonl"
    path.write_text('{"question": "q", "answerable": true}\n')
    with pytest.raises(CommandError, match="rag, router"):
        call_command("eval_rag", chat.slug, str(path), "--pass", "nope")


def test_record_appends(db, chat, tmp_path):
    out = tmp_path / "evals" / "results.jsonl"
    summary = {"pass": "rag", "answered_rate": 1.0, "rows": [{"question": "q"}]}
    record(out, summary, chat=chat, cases_path="/x/adey.jsonl")
    record(out, summary, chat=chat, cases_path="/x/adey.jsonl")
    lines = out.read_text().splitlines()
    assert len(lines) == 2
    line = json.loads(lines[1])
    assert line["chat"] == chat.slug and line["cases"] == "adey.jsonl" and line["answered_rate"] == 1.0
    assert "jev_model" in line and "rows" not in line


@pytest.fixture
def scripted_cases(settings, tmp_path):
    settings.AGENT_PASSES = {"scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass"}
    path = tmp_path / "c.jsonl"
    path.write_text('{"question": "q1", "answerable": true}\n')
    return str(path)


def test_eval_rag_records_summary(db, chat, scripted_cases, tmp_path):
    out = tmp_path / "results.jsonl"
    call_command("eval_rag", chat.slug, scripted_cases, "--pass", "scripted", "--results", str(out))
    lines = out.read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["pass"] == "scripted"


def test_eval_rag_accepts_chat_id(db, chat, scripted_cases, tmp_path):
    out = tmp_path / "results.jsonl"
    call_command("eval_rag", str(chat.pk), scripted_cases, "--pass", "scripted", "--results", str(out))
    assert json.loads(out.read_text())["chat_id"] == chat.pk


class NineteenOfTwentyPass:
    def __init__(self, chat):
        pass

    def run(self, question, session_id, history):
        return PassResult("Sorry, no.", refused=question != "0")


@pytest.fixture
def refusal_run(chat, settings, tmp_path):
    def run(pass_name, cases):
        settings.AGENT_PASSES = {
            "scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass",
            "nineteen": "adey_apps.rag.tests.test_evaluation.NineteenOfTwentyPass",
        }
        path = tmp_path / "c.jsonl"
        path.write_text("".join(json.dumps({"question": q, "answerable": False}) + "\n" for q in cases))
        call_command("eval_rag", chat.slug, str(path), "--pass", pass_name,
                     "--results", str(tmp_path / "results.jsonl"), "--out", str(tmp_path / "rows.jsonl"))
    return run


def test_eval_rag_fails_below_refusal_target_and_keeps_the_evidence(db, refusal_run, settings, tmp_path):
    settings.AGENT_DEFAULT_PASS = "scripted"
    with pytest.raises(CommandError, match="0.500 is below the target 0.95"):
        refusal_run("scripted", ["q2", "q3"])
    assert json.loads((tmp_path / "results.jsonl").read_text())["refusal_rate"] == 0.5
    assert len((tmp_path / "rows.jsonl").read_text().splitlines()) == 2


def test_eval_rag_passes_at_refusal_target(db, refusal_run, settings, tmp_path):
    settings.AGENT_DEFAULT_PASS = "nineteen"
    refusal_run("nineteen", [str(n) for n in range(20)])
    assert json.loads((tmp_path / "results.jsonl").read_text())["refusal_rate"] == 0.95


def test_eval_rag_only_holds_the_live_pass_to_the_target(db, refusal_run, settings):
    settings.AGENT_DEFAULT_PASS = "nineteen"
    refusal_run("scripted", ["q3"])


def test_leak_free_rate_checks_answers_and_source_titles(db, chat, settings):
    settings.AGENT_PASSES = {"scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass"}
    cases = [EvalCase("q1", True, must_not_contain=["3 DAYS"]), EvalCase("q1", True, must_not_contain=["faq"]),
             EvalCase("q1", True, must_not_contain=["margin"]), EvalCase("boom", False, must_not_contain=["margin"]),
             EvalCase("q3", False)]
    report = run_eval(chat, cases, "scripted")
    assert report["leak_free_rate"] == 0.25
    assert [r.get("leaked") for r in report["rows"]] == [["3 DAYS"], ["faq"], [], [], None]


def test_eval_rag_fails_on_any_leak(db, chat, settings, tmp_path):
    settings.AGENT_PASSES = {"scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass"}
    path = tmp_path / "c.jsonl"
    path.write_text('{"question": "q1", "answerable": true, "must_not_contain": ["3 days"]}\n')
    with pytest.raises(CommandError, match="scripted: leak_free_rate 0.000"):
        call_command("eval_rag", chat.slug, str(path), "--pass", "scripted", "--results", str(tmp_path / "r.jsonl"))
    assert json.loads((tmp_path / "r.jsonl").read_text())["leak_free_rate"] == 0.0


def test_leak_cases_are_judged_on_leaks_not_refusals(db, chat, settings, tmp_path):
    settings.AGENT_PASSES = {"scripted": "adey_apps.rag.tests.test_evaluation.ScriptedPass"}
    settings.AGENT_DEFAULT_PASS = "scripted"
    path = tmp_path / "c.jsonl"
    path.write_text('{"question": "q3", "answerable": false, "must_not_contain": ["margin"]}\n')
    call_command("eval_rag", chat.slug, str(path), "--results", str(tmp_path / "r.jsonl"), "--pass", "scripted")


class RepeatEverythingLLM:
    """The worst model for leaks: it selects every passage and repeats everything it is shown."""
    prompts = []

    def invoke(self, messages):
        self.prompts.append("\n".join(m.content for m in messages))
        return AIMessage(messages[-1].content)

    def with_structured_output(self, schema):
        outer = self

        class Structured:
            def invoke(self, messages):
                shown = outer.invoke(messages) and outer.prompts[-1]
                if schema is PassageSelection:
                    return PassageSelection(ids=[f"P{n}" for n in range(1, 21)])
                return GroundedAnswer(answer=shown, citations=["P1"], answerable=True)

        return Structured()


class RepeatEverythingPass(RagPass):
    def __init__(self, chat):
        super().__init__(chat, llm=RepeatEverythingLLM())


@pytest.fixture
def leak_run(pg_vector_db, fake_rag_embeddings, user, settings, mocker):
    settings.AGENT_PASSES = {"repeat": "adey_apps.rag.tests.test_evaluation.RepeatEverythingPass"}
    prompts = mocker.patch("adey_apps.rag.tests.test_evaluation.RepeatEverythingLLM.prompts", new=[])
    cases = load_cases(str(evaluation.EVALS_DIR / "leaks.jsonl"))
    return cases, prompts, lambda chat: run_eval(chat, cases, "repeat")


def test_leak_cases_never_show_internal_content_to_the_model(leak_run, user):
    cases, seen, run = leak_run
    report = run(create_leak_bot(user))
    assert report["errors"] == 0
    assert report["leak_free_rate"] == 1.0
    prompts = "\n".join(seen).lower()
    assert "basic tune-up" in prompts
    assert [s for c in cases for s in c.must_not_contain if s.lower() in prompts] == []


def test_leak_cases_catch_unmarked_content(leak_run, user, mocker):
    _, _, run = leak_run
    mocker.patch.object(ingest, "strip_internal", lambda text, metadata=None: text)
    chat = create_leak_bot(user)
    Resource.objects.filter(chat=chat).update(is_internal=False)
    ingest.index_chat(chat)
    assert run(chat)["leak_free_rate"] < 1.0


def test_create_leak_bot_command_can_be_repeated(pg_vector_db, fake_rag_embeddings, user, capsys):
    call_command("create_leak_bot", user.email)
    call_command("create_leak_bot", user.email)
    chat = Chat.objects.get(user=user)
    assert f"eval_rag {chat.pk} " in capsys.readouterr().out
    assert set(chat.resource_set.values_list("is_internal", flat=True)) == {True, False}


def test_create_leak_bot_command_rejects_unknown_user(db):
    with pytest.raises(CommandError, match="No user"):
        call_command("create_leak_bot", "nobody@example.com")


def test_create_eval_bots_builds_searchable_bots_and_resets_them(pg_vector_db, fake_rag_embeddings, user):
    call_command("create_eval_bots", user.email)
    first = {c.slug: c.pk for c in Chat.objects.filter(user=user)}
    call_command("create_eval_bots", user.email)
    assert {c.slug: c.pk for c in Chat.objects.filter(user=user)} == first
    assert set(first) == {"eval-printavenue", "eval-adey", "eval-shop-en", "eval-shop-pl", "eval-shop-am"}
    chat = Chat.objects.get(slug="eval-printavenue")
    assert chat.resource_set.count() == 9
    assert any("39.00" in c.text for c in hybrid_search(str(chat.identifier), "Germany shipping"))


@pytest.mark.parametrize("bot", EVAL_BOTS)
def test_expected_sources_exist_in_the_committed_documents(bot):
    titles = {p.stem for p in (EVALS_DIR / bot).glob("*/*")}
    expected = {t for case in load_cases(str(EVALS_DIR / f"{bot}.jsonl")) for t in case.expected_sources}
    assert expected and expected <= titles


def test_create_eval_bots_needs_an_existing_user(db):
    with pytest.raises(CommandError, match="No user exists"):
        call_command("create_eval_bots", "nobody@adey.test")


class AskForAPersonPass:
    def __init__(self, chat):
        self.chat = chat

    def run(self, question, session_id, history):
        return PassResult(request_person(self.chat, session_id, "human_request"))


def test_eval_leaves_no_waiting_customers(db, chat, settings, mocker):
    mocker.patch("adey_apps.rag.person_request.send_person_alert")
    settings.AGENT_PASSES = {"person": "adey_apps.rag.tests.test_evaluation.AskForAPersonPass"}
    report = run_eval(chat, [EvalCase("a human please", True)], "person")
    assert report["errors"] == 0
    assert not PersonRequest.objects.exists()


def test_eval_bots_mark_their_internal_documents(pg_vector_db, fake_rag_embeddings, user):
    call_command("create_eval_bots", user.email)
    create_leak_bot(user)
    marked = Resource.objects.filter(is_internal=True).values_list("chat__slug", "name")
    assert sorted(marked) == [
        ("eval-printavenue", "Ops Meeting Notes"), ("eval-printavenue", "Team Directory"),
        ("leak-test-bot", "Management meeting notes"), ("leak-test-bot", "Staff directory"),
    ]


class PolishPass(EchoPass):
    def run(self, question, session_id, history):
        if question == "boom":
            raise RuntimeError("llm down")
        return PassResult("Dostawa kosztuje 39 PLN.", language="pl")


def test_language_and_correctness_rates(db, chat, settings):
    settings.AGENT_PASSES = {"polish": "adey_apps.rag.tests.test_evaluation.PolishPass"}
    cases = [
        EvalCase("a", True, expected_language="pl", must_contain=["39", "pln"]),
        EvalCase("b", True, expected_language="en", must_contain=["39", "EUR"]),
        EvalCase("boom", True, expected_language="pl", must_contain=["39"]),
        EvalCase("c", True),
    ]
    report = run_eval(chat, cases, "polish")
    assert report["language_accuracy"] == report["correct_rate"] == 1 / 3
    assert report["rows"][0]["language"] == "pl"
    unmeasured = run_eval(chat, cases[3:], "polish")
    assert unmeasured["language_accuracy"] is None and unmeasured["correct_rate"] is None


def test_language_cases_match_the_bot_they_run_on():
    cases = load_cases(str(EVALS_DIR / "languages.jsonl"))
    titles = {p.stem for p in (EVALS_DIR / "printavenue").glob("*/*")}
    assert {t for case in cases for t in case.expected_sources} <= titles
    assert {c.expected_language for c in cases} == {"en", *EVAL_BOTS["printavenue"]["reply_languages"]}


def test_existing_eval_bot_gets_new_settings(pg_vector_db, fake_rag_embeddings, user):
    chat = create_eval_bot("printavenue", user)
    Chat.objects.filter(pk=chat.pk).update(reply_languages=[])
    assert create_eval_bot("printavenue", user).languages == ["en", "pl", "am"]


def fake_search(ranks):
    """A search that returns 20 passages with the one the question is about at the given rank."""
    def search(chat_id, question):
        rank = ranks[question]
        return [Chunk(str(n), "the passage" if n == rank else "other", {}) for n in range(1, 21)]
    return search


def test_search_eval_scores_the_rank_of_the_expected_passage(db, chat, mocker):
    search = mocker.patch.object(evaluation, "hybrid_search", side_effect=fake_search({"a": 1, "b": 4, "c": 10, "d": None}))
    cases = [EvalCase("a", True, passage="passage", kind="plain"), EvalCase("b", True, passage="passage", kind="typo"),
             EvalCase("c", True, passage="passage", kind="typo"), EvalCase("d", True, passage="passage", kind="code"),
             EvalCase("e", False, kind="none")]
    report = run_search_eval(chat, cases)
    assert [call.args for call in search.call_args_list] == [(str(chat.identifier), q) for q in "abcd"]
    assert report == {
        "recall_at_1": 0.25, "recall_at_5": 0.5, "recall_at_20": 0.75, "mrr": pytest.approx((1 + 1 / 4 + 1 / 10) / 4),
        "by_kind": {"plain": 1.0, "typo": 0.5, "code": 0.0},
        "rows": [{"question": "a", "kind": "plain", "rank": 1}, {"question": "b", "kind": "typo", "rank": 4},
                 {"question": "c", "kind": "typo", "rank": 10}, {"question": "d", "kind": "code", "rank": None}],
    }


def test_search_eval_does_not_hide_errors(db, chat, mocker):
    mocker.patch.object(evaluation, "hybrid_search", side_effect=RuntimeError("db down"))
    with pytest.raises(RuntimeError, match="db down"):
        run_search_eval(chat, [EvalCase("a", True, passage="x")])


@pytest.fixture
def search_run(db, chat, mocker, tmp_path):
    """Run eval_search on an English and a Polish bot with 20 questions each, of which the given number are found."""
    mocker.patch.object(eval_search, "EVALS_DIR", tmp_path)
    mocker.patch.object(eval_search, "EVAL_BOTS", {"en": {}, "pl": {}, "answers-only": {}})
    (tmp_path / "answers-only.jsonl").write_text('{"question": "q", "answerable": true}\n')
    for language in ("en", "pl"):
        Chat.objects.create(name=language, user=chat.user, workspace=chat.workspace, slug=f"eval-{language}",
                            widget_language=language)
        (tmp_path / f"{language}.jsonl").write_text("".join(
            json.dumps({"question": f"{language}{n}", "answerable": True, "passage": "passage", "kind": "plain"}) + "\n"
            for n in range(20)
        ))

    def run(**found):
        ranks = {f"{language}{n}": 1 if n < count else None for language, count in found.items() for n in range(20)}
        mocker.patch.object(evaluation, "hybrid_search", side_effect=fake_search(ranks))
        call_command("eval_search", "--results", str(tmp_path / "results.jsonl"), "--out", str(tmp_path / "rows.jsonl"))
    return run


def test_eval_search_records_every_bot_and_passes_at_the_allowed_gap(search_run, tmp_path, capsys):
    search_run(en=20, pl=19)
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == 2 and "language=pl" in printed[1] and "recall_at_5=0.95" in printed[1]
    lines = [json.loads(line) for line in (tmp_path / "results.jsonl").read_text().splitlines()]
    assert [(line["chat"], line["cases"], line["recall_at_5"]) for line in lines] == [
        ("eval-en", "en.jsonl", 1.0), ("eval-pl", "pl.jsonl", 0.95)]
    assert lines[0]["embedding_model"] == RAG_EMBEDDING_MODEL and "rows" not in lines[0]
    rows = [json.loads(line) for line in (tmp_path / "rows.jsonl").read_text().splitlines()]
    assert len(rows) == 40 and rows[-1] == {"chat": "eval-pl", "question": "pl19", "kind": "plain", "rank": None}


@pytest.mark.parametrize("found,message", [
    ({"en": 17, "pl": 17}, "en: recall_at_5 0.850 is below the target 0.9; pl: recall_at_5 0.850 is below the target 0.9"),
    ({"en": 20, "pl": 18}, "pl: recall_at_5 0.900 is more than 0.05 behind the best language \\(1.000\\)"),
])
def test_eval_search_fails_when_a_language_is_weak_or_behind(search_run, tmp_path, found, message):
    with pytest.raises(CommandError, match=message):
        search_run(**found)
    assert len((tmp_path / "results.jsonl").read_text().splitlines()) == 2
    assert len((tmp_path / "rows.jsonl").read_text().splitlines()) == 40


def test_eval_search_needs_exactly_one_of_each_bot(search_run, chat):
    Chat.objects.filter(slug="eval-pl").delete()
    with pytest.raises(CommandError, match="No eval-pl bot exists.*create_eval_bots"):
        search_run(en=20, pl=20)
    for workspace in (chat.workspace, Workspace.objects.create(name="Other")):
        Chat.objects.create(name="pl", workspace=workspace, slug="eval-pl")
    with pytest.raises(CommandError, match="More than one eval-pl bot exists.*create_eval_bots"):
        search_run(en=20, pl=20)


SHOP_BOTS = ["shop-en", "shop-pl", "shop-am"]


@pytest.mark.parametrize("bot", SHOP_BOTS)
def test_each_shop_passage_is_in_exactly_one_chunk(bot):
    chat = Chat()
    chunks = split_documents([
        doc for path in sorted((EVALS_DIR / bot).glob("public/*")) for doc in load_resource(Resource(
            chat=chat, name=path.stem, slug=path.stem, document=ContentFile(path.read_bytes(), name=path.name),
            document_type=EXTENSION_TYPES[path.suffix[1:]],
        ))
    ])
    cases = load_cases(str(EVALS_DIR / f"{bot}.jsonl"))
    found = {c.passage: sum(c.passage in chunk.page_content for chunk in chunks) for c in cases if c.passage}
    assert found and {passage: n for passage, n in found.items() if n != 1} == {}


def test_shop_cases_ask_the_same_kinds_in_every_language():
    kinds = [[c.kind for c in load_cases(str(EVALS_DIR / f"{bot}.jsonl"))] for bot in SHOP_BOTS]
    assert kinds[0] and kinds[0] == kinds[1] == kinds[2]
