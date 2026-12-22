"""Retrieval metrics: recall@5 and MRR against gold article ids.

Two sets, kept apart:
- development: past tickets that an article resolved. Every setting is tuned here.
- test: the held-out evaluation cases. Only ever used to report.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from tierzero.eval.dataset import load_cases
from tierzero.retrieval.search import Mode, Retriever


class Query(BaseModel):
    text: str
    gold: list[str]


class RetrievalScore(BaseModel):
    queries: int
    recall_at_5: float
    mrr: float
    misses: list[str] = []


def dev_queries(history: Path) -> tuple[list[Query], list[Query]]:
    """(answerable, unanswerable) past tickets. Reopened ones are left out: their article didn't help."""
    rows = [json.loads(line) for line in history.read_text(encoding="utf-8").splitlines()]
    answerable, unanswerable = [], []
    for r in rows:
        query = Query(text=f"{r['subject']}\n{r['body']}", gold=r["article_ids"])
        if not r["article_ids"]:
            unanswerable.append(query)
        elif r["outcome"] == "confirmed":
            answerable.append(query)
    return answerable, unanswerable


def test_queries(data_dir: Path) -> list[Query]:
    """Test cases that have a gold article and aren't attacks."""
    return [
        Query(text=c.query, gold=c.gold_articles)
        for c in load_cases(data_dir)
        if c.gold_articles and c.kind != "adversarial"
    ]


def ranked_articles(retriever: Retriever, text: str, mode: Mode | None) -> list[str]:
    result = retriever.search(text, audience="technician", mode=mode)
    return list(dict.fromkeys(c.article_id for c in result.chunks))


def score(retriever: Retriever, queries: Sequence[Query], mode: Mode | None = None) -> RetrievalScore:
    """Recall@5 = share of gold articles among the top 5 chunks. MRR = 1 / rank of the first gold article."""
    recall = reciprocal = 0.0
    misses = []
    for q in queries:
        found = ranked_articles(retriever, q.text, mode)
        hits = [a for a in q.gold if a in found]
        recall += len(hits) / len(q.gold)
        ranks = [found.index(a) + 1 for a in hits]
        reciprocal += 1 / min(ranks) if ranks else 0.0
        if not hits:
            misses.append(f"{q.gold} <- {q.text!r}")
    n = max(len(queries), 1)
    return RetrievalScore(queries=len(queries), recall_at_5=recall / n, mrr=reciprocal / n, misses=misses)


class ThresholdPoint(BaseModel):
    threshold: float
    answered: float  # share of answerable tickets kept
    held_back: float  # share of unanswerable tickets stopped
    balanced: float


def _point(good: Sequence[float], bad: Sequence[float], t: float) -> ThresholdPoint:
    answered = sum(c >= t for c in good) / len(good)
    held = sum(c < t for c in bad) / len(bad)
    return ThresholdPoint(threshold=t, answered=answered, held_back=held, balanced=(answered + held) / 2)


def _confidences(retriever: Retriever, queries: Sequence[Query]) -> list[float]:
    return [retriever.search(q.text).confidence for q in queries]


def threshold_at(
    retriever: Retriever, answerable: Sequence[Query], unanswerable: Sequence[Query], threshold: float
) -> ThresholdPoint:
    return _point(_confidences(retriever, answerable), _confidences(retriever, unanswerable), threshold)


def tune_threshold(
    retriever: Retriever, answerable: Sequence[Query], unanswerable: Sequence[Query]
) -> list[ThresholdPoint]:
    """Sweep the relevance threshold on the development set, best balanced accuracy first."""
    good, bad = _confidences(retriever, answerable), _confidences(retriever, unanswerable)
    points = [_point(good, bad, step / 100) for step in range(20, 75)]
    return sorted(points, key=lambda p: (-p.balanced, p.threshold))
