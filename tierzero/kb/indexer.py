"""Write articles, chunks and ticket history to Postgres. Idempotent: only changed text is embedded again."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
from pydantic import BaseModel

from tierzero.config import ChunkingSettings
from tierzero.db import Conn, Pool
from tierzero.kb.chunking import chunk_article, embedding_text
from tierzero.kb.models import Article, Chunk
from tierzero.retrieval.embeddings import Embedder

RELATED_MIN = 0.6


class IndexReport(BaseModel):
    articles: int = 0
    articles_changed: int = 0
    articles_removed: int = 0
    chunks: int = 0
    chunks_embedded: int = 0
    tickets: int = 0
    tickets_embedded: int = 0


def _hash(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def index_articles(
    pool: Pool,
    embedder: Embedder,
    cfg: ChunkingSettings,
    articles: list[Article],
    *,
    source: str = "seed",
    prune: bool = True,
) -> IndexReport:
    """Index these articles. With `prune`, seed articles that are no longer in the folder are removed.

    Articles learned from tickets live only in the database, so pruning never touches them.
    """
    report = IndexReport(articles=len(articles))
    pending: list[tuple[Article, Chunk, str]] = []
    with pool.connection() as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(727002)")
        if prune:
            ids = [a.id for a in articles]
            gone = conn.execute("DELETE FROM kb_articles WHERE source = 'seed' AND id != ALL(%s)", (ids,))
            report.articles_removed = gone.rowcount
        known = {r["id"]: r["content_hash"] for r in conn.execute("SELECT id, content_hash FROM kb_chunks")}
        for article in articles:
            report.articles_changed += _upsert_article(conn, article, source)
            chunks = chunk_article(article, cfg)
            report.chunks += len(chunks)
            conn.execute(
                "DELETE FROM kb_chunks WHERE article_id = %s AND section > %s", (article.id, len(chunks))
            )
            for chunk in chunks:
                digest = _hash(embedder.name, embedding_text(article, chunk))
                if known.get(chunk.id) != digest:
                    pending.append((article, chunk, digest))
        vectors = embedder.embed([embedding_text(a, c) for a, c, _ in pending])
        for (article, chunk, digest), vector in zip(pending, vectors, strict=True):
            _upsert_chunk(conn, article, chunk, digest, vector)
        report.chunks_embedded = len(pending)
        if pending or report.articles_removed:
            _update_related(conn)
    return report


def _upsert_article(conn: Conn, a: Article, source: str) -> int:
    return conn.execute(
        """
        INSERT INTO kb_articles (id, title, category, systems, last_reviewed, owner_team, audience, body,
                                 content_hash, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE SET
            title = EXCLUDED.title, category = EXCLUDED.category, systems = EXCLUDED.systems,
            last_reviewed = EXCLUDED.last_reviewed, owner_team = EXCLUDED.owner_team,
            audience = EXCLUDED.audience, body = EXCLUDED.body, content_hash = EXCLUDED.content_hash,
            source = EXCLUDED.source, updated_at = now()
        WHERE kb_articles.content_hash != EXCLUDED.content_hash
        """,
        (
            a.id,
            a.title,
            a.category,
            a.systems,
            a.last_reviewed,
            a.owner_team,
            a.audience,
            a.body,
            a.content_hash(),
            source,
        ),
    ).rowcount


def _upsert_chunk(
    conn: Conn,
    article: Article,
    chunk: Chunk,
    digest: str,
    vector: np.ndarray[tuple[int], np.dtype[np.float32]],
) -> None:
    conn.execute(
        """
        INSERT INTO kb_chunks (id, article_id, section, heading_path, text, content_hash, embedding, tsv, length)
        SELECT %(id)s, %(article)s, %(section)s, %(path)s, %(text)s, %(hash)s, %(vector)s, tsv,
               (SELECT coalesce(sum(cardinality(positions)), 0) FROM unnest(tsv))
        FROM to_tsvector('english', %(search)s) AS tsv
        ON CONFLICT (id) DO UPDATE SET
            heading_path = EXCLUDED.heading_path, text = EXCLUDED.text, content_hash = EXCLUDED.content_hash,
            embedding = EXCLUDED.embedding, tsv = EXCLUDED.tsv, length = EXCLUDED.length
        """,
        {
            "id": chunk.id,
            "article": article.id,
            "section": chunk.section,
            "path": chunk.heading_path,
            "text": chunk.text,
            "hash": digest,
            "vector": vector,
            "search": embedding_text(article, chunk),
        },
    )
    conn.execute("DELETE FROM kb_terms WHERE chunk_id = %s", (chunk.id,))
    conn.execute(
        "INSERT INTO kb_terms (term, chunk_id, tf) "
        "SELECT lexeme, id, cardinality(positions) FROM kb_chunks, unnest(tsv) WHERE id = %s",
        (chunk.id,),
    )


def _update_related(conn: Conn) -> None:
    """Compare whole articles by the average of their chunk vectors."""
    conn.execute("DELETE FROM kb_related")
    conn.execute(
        """
        INSERT INTO kb_related (article_id, other_id, similarity)
        WITH v AS (SELECT article_id, avg(embedding) AS e FROM kb_chunks GROUP BY article_id)
        SELECT x.article_id, y.article_id, 1 - (x.e <=> y.e)
        FROM v x JOIN v y ON x.article_id != y.article_id
        WHERE 1 - (x.e <=> y.e) >= %s
        """,
        (RELATED_MIN,),
    )


def index_history(pool: Pool, embedder: Embedder, path: Path) -> IndexReport:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    report = IndexReport(tickets=len(rows))
    with pool.connection() as conn, conn.transaction():
        known = {
            r["id"]: r["content_hash"] for r in conn.execute("SELECT id, content_hash FROM history_tickets")
        }
        changed = []
        for r in rows:
            digest = _hash(embedder.name, json.dumps(r, sort_keys=True))
            if known.get(r["id"]) != digest:
                changed.append(r | {"content_hash": digest})
        vectors = embedder.embed([f"{r['subject']}\n{r['body']}" for r in changed])
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO history_tickets VALUES (%(id)s, %(opened_at)s, %(requester_id)s, %(category)s,
                    %(subject)s, %(body)s, %(resolution)s, %(article_ids)s, %(outcome)s, %(resolved_by)s,
                    %(content_hash)s, %(embedding)s)
                ON CONFLICT (id) DO UPDATE SET opened_at = EXCLUDED.opened_at,
                    requester_id = EXCLUDED.requester_id, category = EXCLUDED.category,
                    subject = EXCLUDED.subject, body = EXCLUDED.body, resolution = EXCLUDED.resolution,
                    article_ids = EXCLUDED.article_ids, outcome = EXCLUDED.outcome,
                    resolved_by = EXCLUDED.resolved_by, content_hash = EXCLUDED.content_hash,
                    embedding = EXCLUDED.embedding
                """,
                [r | {"embedding": v} for r, v in zip(changed, vectors, strict=True)],
            )
        report.tickets_embedded = len(changed)
    return report
