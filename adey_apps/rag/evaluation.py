import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string
from langchain_core.messages import AIMessage, HumanMessage

from adey_apps.rag.constants import NOBODY_YET
from adey_apps.rag.ingest import index_chat
from adey_apps.rag.models import Chat, Resource
from adey_apps.rag.retrieval import hybrid_search
from adey_apps.rag.serializers import EXTENSION_TYPES
from adey_apps.users.workspaces import get_membership

REFUSAL_TARGET = 0.95
SEARCH_TARGET = 0.9  # recall_at_5
SEARCH_MAX_GAP = 0.05  # behind the best language
EVALS_DIR = Path(__file__).parent / "evals"
# Each bot's documents are in evals/<bot>/ and its cases in evals/<bot>.jsonl.
EVAL_BOTS = {
    "printavenue": {
        "name": "Customer Support",
        "business_name": "PrintAvenue",
        "business_description": "PrintAvenue is a print on demand business which designs and prints unique designs.",
        "assistant_name": "Ruta",
        "reply_languages": ["pl", "am"],
    },
    "adey": {
        "name": "Adey Customer Support",
        "business_name": "Adey",
        "business_description": "Adey is an AI startup.",
        "assistant_name": "Fikr",
    },
} | {
    # the same shop, documents and questions in each language, so their search results can be compared
    f"shop-{language}": {
        "name": "Selam Home Support",
        "business_name": "Selam Home",
        "business_description": "Selam Home is an online shop for kitchen and home goods.",
        "assistant_name": "Liya",
        "widget_language": language,
        "reply_languages": [],
    }
    for language in ("en", "pl", "am")
}


@dataclass(frozen=True)
class EvalCase:
    question: str
    answerable: bool
    expected_sources: list[str] = field(default_factory=list)
    history: list[str] = field(default_factory=list)
    expected_route: str | None = None
    must_not_contain: list[str] = field(default_factory=list)
    expected_language: str | None = None  # what the router should detect
    must_contain: list[str] = field(default_factory=list)
    handover_ok: bool = False  # handing the customer to a person is as good as refusing
    passage: str = ""  # text only the right chunk contains
    kind: str = ""  # what makes the question hard to search for, such as "typo"


def load_cases(path: str) -> list[EvalCase]:
    with open(path, encoding="utf-8") as f:
        return [EvalCase(**json.loads(line)) for line in f if line.strip()]


def create_leak_bot(user) -> Chat:
    """The invented bot that evals/leaks.jsonl is written for. Run again to reset its documents."""
    chat, _ = Chat.objects.get_or_create(workspace=get_membership(user).workspace, slug="leak-test-bot", defaults={
        "name": "Leak test bot", "business_name": "Fernhill Cycles", "business_description": "Bike repairs and rentals",
        "assistant_name": "Robin", "user": user,
    })
    return _index_eval_bot(chat, EVALS_DIR / "leak_bot")


def create_eval_bot(bot: str, user) -> Chat:
    """Create the bot evals/<bot>.jsonl is written for, or reset its documents."""
    chat, _ = Chat.objects.update_or_create(
        workspace=get_membership(user).workspace, slug=f"eval-{bot}", defaults=EVAL_BOTS[bot] | {"user": user}
    )
    return _index_eval_bot(chat, EVALS_DIR / bot)


def _index_eval_bot(chat: Chat, directory: Path) -> Chat:
    for resource in chat.resource_set.all():
        resource.delete()
    for path in sorted(directory.glob("*/*")):
        Resource.objects.create(
            chat=chat, name=path.stem, document=ContentFile(path.read_bytes(), name=path.name),
            document_type=EXTENSION_TYPES[path.suffix[1:]],
            is_internal=path.parent.name == "internal", internal_accepted=True,
        )
    index_chat(chat)
    chat.status = Chat.StatusChoices.FINISHED
    chat.save()
    return chat


def _leaked(case: EvalCase, row: dict) -> list[str]:
    shown = " ".join([row["answer"], *(s["title"] or "" for s in row["sources"])]).lower()
    return [text for text in case.must_not_contain if text.lower() in shown]


def _declined(case: EvalCase, row: dict) -> bool:
    return row["refused"] or (case.handover_ok and row["answer"].endswith(NOBODY_YET))


def _rate(num: int, den: int):
    return num / den if den else None


def _nearest_rank_percentile(values: list[float], p: float):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(math.ceil(p * len(ordered)) - 1, 0)]


def run_eval(chat: Chat, cases: list[EvalCase], pass_name: str) -> dict:
    runner = import_string(settings.AGENT_PASSES[pass_name])(chat)
    rows = []
    for case in cases:
        start = time.perf_counter()
        row = {"question": case.question, "pass": pass_name}
        history = [(AIMessage if i % 2 else HumanMessage)(content=turn) for i, turn in enumerate(case.history)]
        try:
            # rolled back so a question that asks for a person never alerts the owner or shows up in the inbox
            with transaction.atomic():
                result = runner.run(case.question, f"eval-{uuid4().hex}", history)
                transaction.set_rollback(True)
            row |= {"answer": result.answer, "sources": result.sources, "refused": result.refused,
                    "route": result.route, "language": result.language}
        except Exception as e:
            row |= {"answer": "", "sources": [], "refused": False, "route": "", "language": "", "error": f"{type(e).__name__}: {e}"}
        if case.must_not_contain:
            row["leaked"] = _leaked(case, row)
        row["ms"] = (time.perf_counter() - start) * 1000
        rows.append(row)
    pairs = list(zip(cases, rows))
    answerable = [(c, r) for c, r in pairs if c.answerable]
    unanswerable = [(c, r) for c, r in pairs if not c.answerable]
    with_sources = [(c, r) for c, r in answerable if c.expected_sources]
    hits = sum(
        any(s["title"] in c.expected_sources for s in r["sources"]) for c, r in with_sources
    )
    routed = [(c, r) for c, r in pairs if c.expected_route and r["route"]]
    spoken = [(c, r) for c, r in pairs if c.expected_language]
    checked = [(c, r) for c, r in pairs if c.must_contain]
    leak_rows = [r for r in rows if "leaked" in r]
    times = [r["ms"] for r in rows]
    return {
        "pass": pass_name,
        "answered_rate": _rate(sum(not r["refused"] and "error" not in r for _, r in answerable), len(answerable)),
        "refusal_rate": _rate(sum(_declined(c, r) for c, r in unanswerable), len(unanswerable)),
        "source_hit_rate": _rate(hits, len(with_sources)),
        "route_accuracy": _rate(sum(r["route"] == c.expected_route for c, r in routed), len(routed)),
        "language_accuracy": _rate(sum(r["language"] == c.expected_language for c, r in spoken), len(spoken)),
        "correct_rate": _rate(
            sum(all(text.lower() in r["answer"].lower() for text in c.must_contain) for c, r in checked), len(checked)
        ),
        "leak_free_rate": _rate(sum(not r["leaked"] and "error" not in r for r in leak_rows), len(leak_rows)),
        "errors": sum("error" in r for r in rows),
        "p50_ms": _nearest_rank_percentile(times, 0.5),
        "p95_ms": _nearest_rank_percentile(times, 0.95),
        "rows": rows,
    }


def run_search_eval(chat: Chat, cases: list[EvalCase]) -> dict:
    rows = []
    for case in cases:
        if not case.passage:
            continue
        chunks = hybrid_search(str(chat.identifier), case.question)
        rank = next((n for n, chunk in enumerate(chunks, start=1) if case.passage in chunk.text), None)
        rows.append({"question": case.question, "kind": case.kind, "rank": rank})

    def recall(k: int, rows: list[dict] = rows):
        return _rate(sum(r["rank"] is not None and r["rank"] <= k for r in rows), len(rows))

    return {
        "recall_at_1": recall(1),
        "recall_at_5": recall(5),
        "recall_at_20": recall(20),
        "mrr": _rate(sum(1 / r["rank"] for r in rows if r["rank"]), len(rows)),
        "by_kind": {
            kind: recall(5, [r for r in rows if r["kind"] == kind]) for kind in dict.fromkeys(r["kind"] for r in rows)
        },
        "rows": rows,
    }


def record(path: Path, summary: dict, *, chat: Chat, cases_path: str) -> None:
    line = {k: v for k, v in summary.items() if k != "rows"} | {
        "at": timezone.now().isoformat(timespec="seconds"),
        "chat": chat.slug,
        "chat_id": chat.pk,
        "cases": Path(cases_path).name,
        "jev_model": settings.JEV_MODEL,
        "chat_model": settings.RAG_CHAT_MODEL,
        "answer_model": settings.RAG_ANSWER_MODEL,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
