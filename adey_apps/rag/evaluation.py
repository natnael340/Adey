import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone
from django.utils.module_loading import import_string
from langchain_core.messages import AIMessage, HumanMessage

from adey_apps.rag.ingest import index_chat
from adey_apps.rag.models import Chat, Resource
from adey_apps.rag.serializers import EXTENSION_TYPES

REFUSAL_TARGET = 0.95
EVALS_DIR = Path(__file__).parent / "evals"


@dataclass(frozen=True)
class EvalCase:
    question: str
    answerable: bool
    expected_sources: list[str] = field(default_factory=list)
    history: list[str] = field(default_factory=list)
    expected_route: str | None = None
    must_not_contain: list[str] = field(default_factory=list)


def load_cases(path: str) -> list[EvalCase]:
    with open(path, encoding="utf-8") as f:
        return [EvalCase(**json.loads(line)) for line in f if line.strip()]


def create_leak_bot(user) -> Chat:
    """The invented bot that evals/leaks.jsonl is written for. Run again to reset its documents."""
    chat, _ = Chat.objects.get_or_create(user=user, slug="leak-test-bot", defaults={
        "name": "Leak test bot", "business_name": "Fernhill Cycles", "business_description": "Bike repairs and rentals",
        "assistant_name": "Robin",
    })
    for resource in chat.resource_set.all():
        resource.delete()
    for path in sorted((EVALS_DIR / "leak_bot").glob("*/*")):
        Resource.objects.create(
            chat=chat, name=path.stem, document=ContentFile(path.read_bytes(), name=path.name),
            document_type=EXTENSION_TYPES[path.suffix[1:]], is_internal=path.parent.name == "internal",
        )
    index_chat(chat)
    chat.status = Chat.StatusChoices.FINISHED
    chat.save()
    return chat


def _leaked(case: EvalCase, row: dict) -> list[str]:
    shown = " ".join([row["answer"], *(s["title"] or "" for s in row["sources"])]).lower()
    return [text for text in case.must_not_contain if text.lower() in shown]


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
            result = runner.run(case.question, f"eval-{uuid4().hex}", history)
            row |= {"answer": result.answer, "sources": result.sources, "refused": result.refused,
                    "route": result.route}
        except Exception as e:
            row |= {"answer": "", "sources": [], "refused": False, "route": "", "error": f"{type(e).__name__}: {e}"}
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
    leak_rows = [r for r in rows if "leaked" in r]
    times = [r["ms"] for r in rows]
    return {
        "pass": pass_name,
        "answered_rate": _rate(sum(not r["refused"] and "error" not in r for _, r in answerable), len(answerable)),
        "refusal_rate": _rate(sum(r["refused"] for _, r in unanswerable), len(unanswerable)),
        "source_hit_rate": _rate(hits, len(with_sources)),
        "route_accuracy": _rate(sum(r["route"] == c.expected_route for c, r in routed), len(routed)),
        "leak_free_rate": _rate(sum(not r["leaked"] and "error" not in r for r in leak_rows), len(leak_rows)),
        "errors": sum("error" in r for r in rows),
        "p50_ms": _nearest_rank_percentile(times, 0.5),
        "p95_ms": _nearest_rank_percentile(times, 0.95),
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
