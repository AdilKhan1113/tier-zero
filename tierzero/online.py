"""One demo on the internet for all visitors: the web pages and the worker in one process, and only the rules answer.

Visitors work on a copy of a prepared database. Starting over means making a new copy and throwing the used one
away. Nothing else would work: the audit log can't be edited and the directory can't be emptied, not even from here.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

from tierzero.automation.worker import Worker
from tierzero.config import Settings
from tierzero.db import one
from tierzero.demo import seed_demo
from tierzero.retrieval.embeddings import Embedder, get_embedder
from tierzero.runtime import Runtime
from tierzero.tickets.service import TicketError

log = logging.getLogger("tierzero.online")
MAX_TICKETS, MAX_MESSAGES = 200, 2000  # so that nobody can fill the disk
MIN_SECONDS = 30  # between two fresh starts
GRACE_SECONDS = 10  # for requests that are still using the old copy


@dataclass
class Copy:
    name: str
    rt: Runtime
    stop: threading.Event
    filled: threading.Event  # the demo tickets are there
    worker: threading.Thread | None = None
    used: bool = False  # by a visitor


class Online:
    def __init__(self, settings: Settings, grace: float = GRACE_SECONDS) -> None:
        rules_only = settings.model.model_copy(update={"provider": "baseline"})
        no_email = settings.mail.model_copy(update={"enabled": False})
        self.settings = settings.model_copy(update={"model": rules_only, "mail": no_email})
        self.grace = grace
        self._name = urlsplit(settings.database_url).path.lstrip("/")
        self._embedder: Embedder | None = None
        self._busy = threading.Lock()
        self._copy: Copy | None = None
        self._started_over = float("-inf")

    @property
    def rt(self) -> Runtime:
        return self._current().rt

    @property
    def used(self) -> bool:
        """Whether a visitor has changed anything since the last fresh start."""
        return self._current().used

    def touch(self) -> None:
        self._current().used = True

    def prepare(self) -> None:
        """Everything that takes long: the tables, the directory and the search index. Quick if it's there already."""
        rt = Runtime.open(self.settings, self._url(self._prepared), self._load_embedder())
        rt.index()
        rt.close()

    def start(self) -> None:
        """The page opens at once, and the demo tickets arrive while the first visitor is still looking around."""
        self.prepare()
        for name in self._leftovers():
            self._drop(name)
        self._copy = self._fresh()

    def start_over(self) -> None:
        """The old copy keeps working until the new one is ready, so nobody sees an error page."""
        if not self._busy.acquire(blocking=False):
            raise TicketError("The demo is starting over right now. It takes a few seconds.")
        try:
            if time.monotonic() - self._started_over < MIN_SECONDS:
                raise TicketError("The demo has just started over. Try again in half a minute.")
            fresh = self._fresh()
            fresh.filled.wait()
            old, self._copy = self._current(), fresh
            self._started_over = time.monotonic()
        finally:
            self._busy.release()
        threading.Timer(self.grace, self._throw_away, (old,)).start()

    def close(self) -> None:
        if self._copy:
            self._throw_away(self._copy)

    # ---- copies ----

    @property
    def _prepared(self) -> str:
        return f"{self._name}_prepared"

    def _current(self) -> Copy:
        if self._copy is None:
            raise RuntimeError("the demo hasn't started")
        return self._copy

    def _fresh(self) -> Copy:
        name = f"{self._name}_visitors_{time.time_ns()}"
        self._admin(sql.SQL("CREATE DATABASE {} TEMPLATE {}"), name, self._prepared)
        rt = Runtime.open(self.settings, self._url(name), self._load_embedder())
        copy = Copy(name, rt, threading.Event(), threading.Event())
        copy.worker = threading.Thread(target=self._work, args=(copy,), name=name, daemon=True)
        copy.worker.start()
        return copy

    def _work(self, copy: Copy) -> None:
        try:
            log.info("%s demo tickets added", seed_demo(copy.rt))
        except Exception:  # the demo is still worth showing without them
            log.exception("adding the demo tickets failed")
        copy.filled.set()
        Worker(copy.rt).run_forever(copy.stop, 1, 1.0)

    def _throw_away(self, copy: Copy) -> None:
        copy.stop.set()
        if copy.worker:
            copy.worker.join(timeout=30)
        copy.rt.close()
        self._drop(copy.name)

    def _drop(self, name: str) -> None:
        self._admin(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)"), name)

    def _leftovers(self) -> list[str]:
        """Copies of a process that was killed."""
        with psycopg.connect(self._url("postgres")) as conn:
            rows = conn.execute(
                "SELECT datname FROM pg_database WHERE starts_with(datname, %s)", (f"{self._name}_visitors_",)
            )
            return [r[0] for r in rows]

    def _admin(self, statement: sql.SQL, *names: str) -> None:
        with psycopg.connect(self._url("postgres"), autocommit=True) as conn:
            conn.execute(statement.format(*map(sql.Identifier, names)))

    def _url(self, name: str) -> str:
        return urlunsplit(urlsplit(self.settings.database_url)._replace(path=f"/{name}"))

    def _load_embedder(self) -> Embedder:
        """Once for all copies, because the model is the largest thing in memory."""
        if self._embedder is None:
            self._embedder = get_embedder(self.settings.retrieval.embedding_model, self.settings.cache_dir)
        return self._embedder


def check_room(rt: Runtime) -> None:
    """Refuse new text when the shared demo is full."""
    with rt.pool.connection() as conn:
        n = one(
            conn,
            "SELECT (SELECT count(*) FROM tickets WHERE channel IN ('portal', 'email')) AS tickets, "
            "(SELECT count(*) FROM ticket_messages) AS messages",
        )
    if n["tickets"] >= MAX_TICKETS or n["messages"] >= MAX_MESSAGES:
        raise TicketError("This demo is full. Choose “Start over” on the first page to empty it.")
