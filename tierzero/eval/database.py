"""Every evaluation run gets its own database, so tickets and learned articles from the demo can't leak into it."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
from psycopg import sql

from tierzero.config import Settings
from tierzero.runtime import Runtime


@contextmanager
def temporary_copy(base_url: str, template: str | None = None) -> Iterator[str]:
    """A new database next to the configured one, dropped at the end. A template is copied, which is much faster."""
    parts = urlsplit(base_url)
    name = f"tierzero_eval_{uuid4().hex[:10]}"
    server = urlunsplit(parts._replace(path="/postgres"))
    create = sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))
    if template:
        create += sql.SQL(" TEMPLATE {}").format(sql.Identifier(urlsplit(template).path.lstrip("/")))
    with psycopg.connect(server, autocommit=True) as conn:
        conn.execute(create)
    try:
        yield urlunsplit(parts._replace(path=f"/{name}"))
    finally:
        with psycopg.connect(server, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@contextmanager
def indexed_database(settings: Settings) -> Iterator[str]:
    """The freshly indexed knowledge base and nothing else. Runs copy it."""
    with temporary_copy(settings.database_url) as url:
        rt = Runtime.open(settings, url)
        rt.index()
        rt.close()
        yield url
