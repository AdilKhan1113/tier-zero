from __future__ import annotations

from typing import Any

from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.state import AgentState

KNOWN_ISSUE_SIMILARITY = 0.6
KNOWN_ISSUE_COUNT = 3
MAX_CHUNKS = 10


def merge_chunks(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = {c["id"] for c in old}
    return (old + [c for c in new if c["id"] not in seen])[:MAX_CHUNKS]


def retrieve(state: AgentState, deps: Deps) -> Step:
    """First search, with the ticket's own words. The agent can search again with better ones."""
    found = deps.retriever.search(state["text"], audience="employee")
    past = deps.retriever.similar_tickets(state["text"], limit=KNOWN_ISSUE_COUNT)
    known = sum(t.similarity >= KNOWN_ISSUE_SIMILARITY for t in past) >= KNOWN_ISSUE_COUNT
    chunks = [c.model_dump(mode="json") for c in found.chunks]
    summary = f"Best match {found.confidence:.2f}: {', '.join(c.ref for c in found.chunks) or 'nothing'}"
    if found.conflicts:
        summary += f". Conflict: {found.conflicts[0].newer} is newer than {found.conflicts[0].older}"
    return Step(
        {
            "chunks": chunks,
            "confidence": found.confidence,
            "conflicts": [c.model_dump() for c in found.conflicts],
            "known_issue": known,
        },
        summary,
        detail={
            "sources": [
                {
                    "ref": c.ref,
                    "title": c.title,
                    "similarity": round(c.similarity, 3),
                    "score": round(c.score, 4),
                    "vector_rank": c.vector_rank,
                    "keyword_rank": c.keyword_rank,
                    "rerank_score": c.rerank_score,
                }
                for c in found.chunks
            ],
            "conflicts": [c.describe() for c in found.conflicts],
            "similar_tickets": [t.id for t in past],
            "known_issue": known,
        },
    )
