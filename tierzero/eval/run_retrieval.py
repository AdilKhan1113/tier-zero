"""Compare retrieval modes on the development and test sets, and save the result."""

from __future__ import annotations

import time

from tierzero.db import one
from tierzero.eval.records import RetrievalArm, RetrievalRun, save
from tierzero.eval.retrieval_eval import dev_queries, score, test_queries, threshold_at
from tierzero.retrieval.reranker import Reranker
from tierzero.retrieval.search import Mode, Retriever
from tierzero.runtime import Runtime

NAMES: dict[Mode, str] = {
    "vector": "Vector only",
    "keyword": "Keyword only (BM25)",
    "hybrid": "Hybrid (RRF)",
}
WITH_RERANKER = "Hybrid + reranker"


def run_retrieval(rt: Runtime, reranker: Reranker | None = None) -> RetrievalRun:
    """Compare the kinds of search. `reranker` adds the comparison with reranking, whether it's in use or not."""
    s = rt.settings
    answerable, unanswerable = dev_queries(s.data_dir / "tickets" / "history.jsonl")
    test = test_queries(s.data_dir)

    def arm(name: str, retriever: Retriever, mode: Mode) -> RetrievalArm:
        development = score(retriever, answerable, mode)
        started = time.perf_counter()
        tested = score(retriever, test, mode)
        ms = (time.perf_counter() - started) * 1000 / len(test)
        return RetrievalArm(name=name, development=development, test=tested, ms=ms)

    plain = rt.retriever.without_reranker()
    arms = [arm(label, plain, mode) for mode, label in NAMES.items()]
    reranker = reranker or rt.retriever.reranker
    if reranker is not None:
        arms.append(arm(WITH_RERANKER, Retriever(rt.pool, rt.embedder, s.retrieval, reranker), "hybrid"))
    with rt.pool.connection() as conn:
        counts = one(
            conn, "SELECT (SELECT count(*) FROM kb_articles) AS a, (SELECT count(*) FROM kb_chunks) AS c"
        )
    run = RetrievalRun(
        embedding_model=rt.embedder.name,
        reranker=reranker.name if reranker else "none",
        in_use=WITH_RERANKER if rt.retriever.reranker else NAMES[s.retrieval.mode],
        settings={
            "chunk target": s.chunking.target_tokens,
            "chunk minimum": s.chunking.min_tokens,
            "overlap": s.chunking.overlap_tokens,
            "candidates": s.retrieval.candidates,
            "top k": s.retrieval.top_k,
            "RRF k": s.retrieval.rrf_k,
        },
        articles=counts["a"],
        chunks=counts["c"],
        arms=arms,
        threshold=threshold_at(rt.retriever, answerable, unanswerable, s.retrieval.min_relevance),
    )
    save(run, s.docs_dir / "results" / "retrieval.json")
    return run
