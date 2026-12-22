"""Postgres access: one pool, ordered SQL migrations, dict rows."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg
from pgvector.psycopg import register_vector
from psycopg import Connection, sql
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

MIGRATIONS = Path(__file__).parent / "migrations"
Conn = Connection[DictRow]
Pool = ConnectionPool[Conn]


def ensure_database(url: str) -> None:
    """Create the database if it doesn't exist (local development, tests and evaluation)."""
    parts = urlsplit(url)
    name = parts.path.lstrip("/")
    admin = urlunsplit(parts._replace(path="/postgres"))
    with psycopg.connect(admin, autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def migrate(url: str) -> list[str]:
    """Apply migrations that haven't run yet. Safe to call on every start and from several processes."""
    applied: list[str] = []
    with psycopg.connect(url) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(727001)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name not in done:
                conn.execute(path.read_bytes())
                conn.execute("INSERT INTO schema_migrations VALUES (%s)", (path.name,))
                applied.append(path.name)
    return applied


def _configure(conn: Conn) -> None:
    register_vector(conn)


def open_pool(url: str, max_size: int = 10) -> Pool:
    pool: Pool = ConnectionPool(
        url,
        min_size=1,
        max_size=max_size,
        kwargs={"row_factory": dict_row, "autocommit": True},
        configure=_configure,
        open=True,
    )
    pool.wait(timeout=30)
    return pool


def one(conn: Conn, query: str, params: Any = None) -> DictRow:
    """Exactly one row, or a clear error."""
    row = conn.execute(query, params).fetchone()
    if row is None:
        raise LookupError("expected a row, found none")
    return row


def now() -> datetime:
    return datetime.now(UTC)
