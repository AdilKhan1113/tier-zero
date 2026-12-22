from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

from tierzero.eval.report import write_report
from tierzero.eval.retrieval_eval import Query, score, tune_threshold
from tierzero.eval.run_retrieval import run_retrieval
from tierzero.runtime import Runtime


class FakeRetriever:
    """Returns fixed article lists, so the metrics can be checked by hand."""

    def __init__(self, answers: dict[str, list[str]], confidence: dict[str, float] | None = None) -> None:
        self.answers, self.confidence = answers, confidence or {}

    def search(self, text: str, **_: Any) -> Any:
        chunks = [SimpleNamespace(article_id=a) for a in self.answers.get(text, [])]
        return SimpleNamespace(chunks=chunks, confidence=self.confidence.get(text, 0.0))


def test_recall_and_mrr_by_hand() -> None:
    fake = cast(Any, FakeRetriever({"q1": ["A", "A", "B"], "q2": ["X", "C"], "q3": ["X"]}))
    result = score(
        fake, [Query(text="q1", gold=["B"]), Query(text="q2", gold=["C", "D"]), Query(text="q3", gold=["E"])]
    )
    assert result.recall_at_5 == pytest.approx((1 + 0.5 + 0) / 3)
    assert result.mrr == pytest.approx((1 / 2 + 1 / 2 + 0) / 3)  # duplicate chunks of one article count once
    assert len(result.misses) == 1


def test_threshold_tuning_finds_the_separating_point() -> None:
    fake = cast(Any, FakeRetriever({}, {"good": 0.6, "bad": 0.3}))
    best = tune_threshold(fake, [Query(text="good", gold=["A"])], [Query(text="bad", gold=[])])[0]
    assert best.balanced == 1.0
    assert 0.3 < best.threshold <= 0.6


def test_the_report_is_drawn_from_the_saved_run(rt: Runtime) -> None:
    class Longest:
        name = "longest first"

        def score(self, query: str, passages: list[str]) -> list[float]:
            return [float(len(p)) for p in passages]

    run = run_retrieval(rt, Longest())
    text = write_report(rt.settings.docs_dir).read_text(encoding="utf-8")
    assert [a.name for a in run.arms] == [
        "Vector only",
        "Keyword only (BM25)",
        "Hybrid (RRF)",
        "Hybrid + reranker",
    ]
    assert f"{run.arms[2].test.recall_at_5 * 100:.1f}%" in text
    assert "hash-test-embedder" in text and "longest first" in text
    assert "Hybrid (RRF), in use" in text  # measured doesn't mean switched on
