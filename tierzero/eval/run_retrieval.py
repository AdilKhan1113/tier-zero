"""Compare retrieval modes on the development and test sets, and save the result."""

from __future__ import annotations

from tierzero.db import one
from tierzero.eval.records import RetrievalArm, RetrievalRun, save
from tierzero.eval.retrieval_eval import dev_queries, score, test_queries, threshold_at
from tierzero.retrieval.search import Mode
from tierzero.runtime import Runtime


def run_retrieval(rt: Runtime) -> RetrievalRun:
    s = rt.settings
    answerable, unanswerable = dev_queries(s.data_dir / "tickets" / "history.jsonl")
    test = test_queries(s.data_dir)
    names: dict[Mode, str] = {
        "vector": "Vector only",
        "keyword": "Keyword only (BM25)",
        "hybrid": "Hybrid (RRF)",
    }
    plain = rt.retriever.without_reranker()
    arms = [
        RetrievalArm(name=label, development=score(plain, answerable, mode), test=score(plain, test, mode))
        for mode, label in names.items()
    ]
    if rt.retriever.reranker is not None:
        arms.append(
            RetrievalArm(
                name="Hybrid + reranker",
                development=score(rt.retriever, answerable, "hybrid"),
                test=score(rt.retriever, test, "hybrid"),
            )
        )
    with rt.pool.connection() as conn:
        counts = one(
            conn, "SELECT (SELECT count(*) FROM kb_articles) AS a, (SELECT count(*) FROM kb_chunks) AS c"
        )
    run = RetrievalRun(
        embedding_model=rt.embedder.name,
        reranker=s.retrieval.reranker,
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
