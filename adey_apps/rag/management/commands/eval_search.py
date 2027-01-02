import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from adey_apps.rag.db import RAG_EMBEDDING_MODEL
from adey_apps.rag.evaluation import (
    EVAL_BOTS, EVALS_DIR, SEARCH_MAX_GAP, SEARCH_TARGET, load_cases, record, run_search_eval,
)
from adey_apps.rag.models import Chat


class Command(BaseCommand):
    help = "Measure how often search finds the right passage in each language, without asking a model for answers"

    def add_arguments(self, parser):
        parser.add_argument("--out", type=str, default=None)
        parser.add_argument("--results", type=Path, default=EVALS_DIR / "results.jsonl")

    def handle(self, out, results, **options):
        runs = []
        for bot in EVAL_BOTS:
            cases_path = f"{EVALS_DIR / bot}.jsonl"
            cases = load_cases(cases_path)
            if not any(case.passage for case in cases):
                continue
            slug = f"eval-{bot}"
            chats = list(Chat.objects.filter(slug=slug)[:2])
            if not chats:
                raise CommandError(f"No {slug} bot exists; run create_eval_bots <your-user-email> first.")
            if len(chats) > 1:
                raise CommandError(f"More than one {slug} bot exists; keep only the one create_eval_bots made for you.")
            runs.append((chats[0], cases, cases_path))

        recalls = {}
        all_rows = []
        for chat, cases, cases_path in runs:
            report = {"pass": "search", "language": chat.widget_language} | run_search_eval(chat, cases)
            all_rows += [{"chat": chat.slug} | row for row in report.pop("rows")]
            recalls[chat.widget_language] = report["recall_at_5"]
            shown = {k: v for k, v in report.items() if k != "by_kind"} | report["by_kind"]
            self.stdout.write(
                " ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in shown.items())
            )
            record(results, report | {"embedding_model": RAG_EMBEDDING_MODEL}, chat=chat, cases_path=cases_path)
        if out:
            with open(out, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(row) + "\n" for row in all_rows)

        best = max(recalls.values())
        problems = []
        for language, recall in recalls.items():
            if recall < SEARCH_TARGET:
                problems.append(f"{language}: recall_at_5 {recall:.3f} is below the target {SEARCH_TARGET}")
            # rounded because 1.0 - 0.95 is slightly more than 0.05 in floats
            if round(best - recall, 6) > SEARCH_MAX_GAP:
                problems.append(
                    f"{language}: recall_at_5 {recall:.3f} is more than {SEARCH_MAX_GAP} behind the best language ({best:.3f})"
                )
        if problems:
            raise CommandError("; ".join(problems))
