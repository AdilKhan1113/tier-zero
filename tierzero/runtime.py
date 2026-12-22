"""Builds the shared pieces from the settings: the database pool, the embedder and the retriever."""

from __future__ import annotations

from dataclasses import dataclass

from langgraph.checkpoint.postgres import PostgresSaver

from tierzero.config import Settings
from tierzero.db import Pool, ensure_database, migrate, open_pool
from tierzero.kb.indexer import IndexReport, index_articles, index_history
from tierzero.kb.loader import load_articles
from tierzero.learning.staleness import refresh_health
from tierzero.mockdir.directory import seed_directory
from tierzero.retrieval.embeddings import Embedder, get_embedder
from tierzero.retrieval.reranker import get_reranker
from tierzero.retrieval.search import Retriever


@dataclass
class Runtime:
    settings: Settings
    pool: Pool
    embedder: Embedder
    retriever: Retriever

    @classmethod
    def open(
        cls, settings: Settings, database_url: str | None = None, embedder: Embedder | None = None
    ) -> Runtime:
        url = database_url or settings.database_url
        ensure_database(url)
        migrate(url)
        pool = open_pool(url)
        PostgresSaver(pool).setup()
        with pool.connection() as conn:
            seed_directory(conn, settings.data_dir / "directory.json")
        embedder = embedder or get_embedder(settings.retrieval.embedding_model, settings.cache_dir)
        reranker = get_reranker(settings.retrieval.reranker, settings.cache_dir)
        return cls(settings, pool, embedder, Retriever(pool, embedder, settings.retrieval, reranker))

    def index(self) -> IndexReport:
        data = self.settings.data_dir
        report = index_articles(self.pool, self.embedder, self.settings.chunking, load_articles(data / "kb"))
        history = index_history(self.pool, self.embedder, data / "tickets" / "history.jsonl")
        report.tickets, report.tickets_embedded = history.tickets, history.tickets_embedded
        refresh_health(self.pool, self.settings.staleness)
        return report

    def close(self) -> None:
        self.pool.close()
