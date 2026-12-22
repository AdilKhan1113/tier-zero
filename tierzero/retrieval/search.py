"""Hybrid search over the knowledge base: vectors + BM25, fused, filtered and optionally reranked."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from pydantic import BaseModel

from tierzero.config import RetrievalSettings
from tierzero.db import Conn, Pool
from tierzero.kb.models import Audience, RetrievedChunk
from tierzero.retrieval.embeddings import Embedder
from tierzero.retrieval.fusion import reciprocal_rank_fusion
from tierzero.retrieval.reranker import Reranker

Mode = Literal["vector", "keyword", "hybrid"]

VISIBLE = """(%(audience)s = 'technician' OR a.audience = 'employee')
    AND (%(category)s::text IS NULL OR a.category = %(category)s) AND a.retired_at IS NULL"""

VECTOR_SQL = f"""
SELECT c.id, 1 - (c.embedding <=> %(vector)s) AS score
FROM kb_chunks c JOIN kb_articles a ON a.id = c.article_id
WHERE {VISIBLE}
ORDER BY c.embedding <=> %(vector)s, c.id
LIMIT %(limit)s
"""  # noqa: S608  (VISIBLE is a constant)

# Okapi BM25 (k1 = 1.2, b = 0.75). ts_rank isn't used because it has no inverse document frequency:
# it would weigh "please" as heavily as "VPN".
KEYWORD_SQL = f"""
WITH query AS (
    SELECT DISTINCT unnest(tsvector_to_array(to_tsvector('english', %(query)s))) AS term
), stats AS (
    SELECT count(*)::float AS n, avg(length)::float AS avg_length FROM kb_chunks
), idf AS (
    SELECT t.term, ln(1 + (s.n - count(*) + 0.5) / (count(*) + 0.5)) AS idf
    FROM kb_terms t JOIN query USING (term) CROSS JOIN stats s
    GROUP BY t.term, s.n
)
SELECT c.id,
       sum(idf.idf * t.tf * 2.2 / (t.tf + 1.2 * (0.25 + 0.75 * c.length / s.avg_length))) AS score
FROM idf
JOIN kb_terms t USING (term)
JOIN kb_chunks c ON c.id = t.chunk_id
JOIN kb_articles a ON a.id = c.article_id
CROSS JOIN stats s
WHERE {VISIBLE}
GROUP BY c.id
ORDER BY score DESC, c.id
LIMIT %(limit)s
"""  # noqa: S608

CHUNK_SQL = """
SELECT c.id, c.article_id, c.section, a.title, c.heading_path, c.text, a.category, a.systems, a.audience,
       a.last_reviewed, 1 - (c.embedding <=> %(vector)s) AS similarity, coalesce(h.flagged, false) AS flagged
FROM kb_chunks c JOIN kb_articles a ON a.id = c.article_id LEFT JOIN article_health h ON h.article_id = a.id
WHERE c.id = ANY(%(ids)s)
"""

# Two articles on the same subject, reviewed long enough apart that one has probably replaced the other.
CONFLICT_SIMILARITY = 0.78
CONFLICT_GAP = timedelta(days=365)


class Conflict(BaseModel):
    newer: str
    older: str
    newer_reviewed: str
    older_reviewed: str

    def describe(self) -> str:
        return (
            f"{self.newer} (reviewed {self.newer_reviewed}) and {self.older} (reviewed {self.older_reviewed}) "
            f"cover the same subject. The newer one was used."
        )


class SearchResult(BaseModel):
    chunks: list[RetrievedChunk]
    confidence: float
    conflicts: list[Conflict] = []


class PastTicket(BaseModel):
    id: str
    subject: str
    body: str
    resolution: str
    category: str
    article_ids: list[str]
    outcome: str
    similarity: float


class Retriever:
    def __init__(
        self, pool: Pool, embedder: Embedder, cfg: RetrievalSettings, reranker: Reranker | None = None
    ) -> None:
        self.pool, self.embedder, self.cfg, self.reranker = pool, embedder, cfg, reranker

    def without_reranker(self) -> Retriever:
        return Retriever(self.pool, self.embedder, self.cfg)

    def search(
        self,
        query: str,
        *,
        audience: Audience = "employee",
        category: str | None = None,
        mode: Mode | None = None,
        top_k: int | None = None,
        prefer_newer: bool = True,
    ) -> SearchResult:
        mode = mode or self.cfg.mode
        top_k = top_k or self.cfg.top_k
        vector = self.embedder.embed_query(query)
        params: dict[str, Any] = {
            "vector": vector,
            "query": query,
            "audience": audience,
            "category": category,
            "limit": self.cfg.candidates,
        }
        with self.pool.connection() as conn:
            by_vector = [] if mode == "keyword" else self._ids(conn, VECTOR_SQL, params)
            by_keyword = [] if mode == "vector" else self._ids(conn, KEYWORD_SQL, params)
            fused = reciprocal_rank_fusion([r for r in (by_vector, by_keyword) if r], self.cfg.rrf_k)
            fused = fused[: self.cfg.candidates]
            ids = [i for i, _ in fused]
            rows = {r["id"]: r for r in conn.execute(CHUNK_SQL, {"vector": vector, "ids": ids})}
            chunks = [
                RetrievedChunk(
                    **rows[i],
                    score=score,
                    vector_rank=by_vector.index(i) + 1 if i in by_vector else None,
                    keyword_rank=by_keyword.index(i) + 1 if i in by_keyword else None,
                )
                for i, score in fused
            ]
            if self.reranker and chunks:
                chunks = self._rerank(query, chunks)
            conflicts = self._conflicts(conn, chunks[:top_k])
        if prefer_newer and conflicts:
            # The outdated article is dropped, not just moved down. A model that sees both may mix them.
            outdated = {c.older for c in conflicts}
            chunks = [c for c in chunks if c.article_id not in outdated]
        top = chunks[:top_k]
        return SearchResult(
            chunks=top, confidence=max((c.similarity for c in top), default=0.0), conflicts=conflicts
        )

    @staticmethod
    def _ids(conn: Conn, query: str, params: dict[str, Any]) -> list[str]:
        return [r["id"] for r in conn.execute(query, params)]

    def _rerank(self, query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
        assert self.reranker is not None
        scores = self.reranker.score(query, [f"{c.title}\n{c.text}" for c in chunks])
        for chunk, score in zip(chunks, scores, strict=True):
            chunk.rerank_score = score
        return sorted(chunks, key=lambda c: (-(c.rerank_score or 0.0), c.id))

    @staticmethod
    def _conflicts(conn: Conn, chunks: list[RetrievedChunk]) -> list[Conflict]:
        reviewed = {c.article_id: c.last_reviewed for c in chunks}
        rows = conn.execute(
            "SELECT article_id, other_id FROM kb_related "
            "WHERE article_id = ANY(%(ids)s) AND other_id = ANY(%(ids)s) AND similarity >= %(min)s",
            {"ids": list(reviewed), "min": CONFLICT_SIMILARITY},
        )
        return [
            Conflict(
                newer=r["article_id"],
                older=r["other_id"],
                newer_reviewed=reviewed[r["article_id"]].isoformat(),
                older_reviewed=reviewed[r["other_id"]].isoformat(),
            )
            for r in rows
            if reviewed[r["article_id"]] - reviewed[r["other_id"]] > CONFLICT_GAP
        ]

    def similar_tickets(self, query: str, limit: int = 3) -> list[PastTicket]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT id, subject, body, resolution, category, article_ids, outcome, "
                "1 - (embedding <=> %(v)s) AS similarity FROM history_tickets "
                "ORDER BY embedding <=> %(v)s, id LIMIT %(limit)s",
                {"v": self.embedder.embed_query(query), "limit": limit},
            ).fetchall()
        return [PastTicket(**r) for r in rows]
