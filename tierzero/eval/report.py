"""Draw docs/RESULTS.md from the saved runs. Nobody types a number into that file."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from tierzero.eval.records import LearningRun, RetrievalRun

HEADER = """# Results

This file is written by `tierzero eval`. Don't edit it by hand: the numbers come from the JSON files in
`docs/results/`. How each number is worked out is in [EVAL.md](EVAL.md).

Every ticket behind these numbers is synthetic, and Quillhaven Freight is a fictional company. The numbers
show how the system behaves on this test set. They aren't a forecast for a real service desk.
"""


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [f"| {' | '.join(headers)} |", f"|{'|'.join('---' for _ in headers)}|"]
    return "\n".join(lines + [f"| {' | '.join(r)} |" for r in rows])


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def retrieval_section(run: RetrievalRun) -> str:
    rows = [
        [
            a.name,
            pct(a.test.recall_at_5),
            f"{a.test.mrr:.3f}",
            pct(a.development.recall_at_5),
            f"{a.development.mrr:.3f}",
        ]
        for a in run.arms
    ]
    settings = ", ".join(f"{k} {v}" for k, v in run.settings.items())
    first = run.arms[0]
    t = run.threshold
    return f"""## Retrieval

{table(["Mode", "Recall@5 (test)", "MRR (test)", "Recall@5 (development)", "MRR (development)"], rows)}

- Run {run.ran_at}. Embedding model: {run.embedding_model}. Reranker: {run.reranker}.
- {run.articles} articles in {run.chunks} chunks. Settings: {settings}.
- Test: {first.test.queries} held-out evaluation tickets that have a gold article. Development:
  {first.development.queries} past tickets, the only data used for tuning.
- Relevance threshold {t.threshold:.2f}: on the development set it lets {pct(t.answered)} of answerable tickets
  through and stops {pct(t.held_back)} of tickets that no article answers.
- One ticket is worth {100 / first.test.queries:.1f} points of recall on the test set, so a gap of two or three
  points between modes could be chance. The mode in use was picked on the development set and wasn't changed
  after seeing the test numbers.
"""


def learning_section(run: LearningRun) -> str:
    hits = [f for f in run.flagged if f.outdated]
    wrong = [f for f in run.flagged if not f.outdated]
    rows = [[f.article, "yes" if f.outdated else "no", str(f.after_uses), f.day] for f in run.flagged]
    uses = list(run.rates[0].flagged)
    chances = [[pct(r.true_rate), *(pct(r.flagged[n]) for n in uses)] for r in run.rates]
    s = run.settings
    return f"""## Articles that stopped working

Replaying the {run.tickets} past tickets in order, the rule found {len(hits)} of the {len(run.outdated)} articles that
are wrong on purpose, and flagged {len(wrong)} of the {run.articles_used - len(run.outdated)} others that were used.

{table(["Flagged article", "Really outdated", "Tickets needed", "Date of the flag"], rows)}

Two articles say little about error rates, so here is the exact chance that an article gets flagged, by how often it
really fails. Up to {pct(float(s["failure_rate_threshold"]))}, a flag is a false alarm.

{table(["True failure rate", *(f"within {n} tickets" for n in uses)], chances)}

- Run {run.ran_at}. An article is flagged when P(failure rate > {s["failure_rate_threshold"]}) is above
  {s["probability_threshold"]}, after at least {s["min_outcomes"]} tickets.
"""


def write_report(docs_dir: Path) -> Path:
    results = docs_dir / "results"
    parts = [HEADER]
    retrieval = results / "retrieval.json"
    if retrieval.exists():
        parts.append(
            retrieval_section(RetrievalRun.model_validate_json(retrieval.read_text(encoding="utf-8")))
        )
    learning = results / "learning.json"
    if learning.exists():
        parts.append(learning_section(LearningRun.model_validate_json(learning.read_text(encoding="utf-8"))))
    out = docs_dir / "RESULTS.md"
    out.write_text("\n".join(parts), encoding="utf-8")
    return out
