"""Every test that needs Postgres gets its own database, copied from a template that is built once."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from tierzero.api.app import create_app
from tierzero.config import ROOT, RetrievalSettings, Settings
from tierzero.db import Pool, open_pool
from tierzero.mockdir.directory import Directory
from tierzero.runtime import Runtime
from tierzero.tickets.store import NewAttachment, TicketStore

BASE_URL = os.environ.get("TIERZERO_DATABASE_URL", "postgresql://tierzero:tierzero@localhost:5432/tierzero")


def url_for(name: str) -> str:
    return urlunsplit(urlsplit(BASE_URL)._replace(path=f"/{name}"))


def admin(statement: str) -> None:
    with psycopg.connect(url_for("postgres"), autocommit=True) as conn:
        conn.execute(statement)  # type: ignore[arg-type]


@pytest.fixture(scope="session")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    docs: Path = tmp_path_factory.mktemp("docs")
    return Settings(
        database_url=url_for("unused"),
        docs_dir=docs,
        data_dir=ROOT / "data",
        # The hash embedder scores lower than a real model, so the threshold is lower too.
        retrieval=RetrievalSettings(embedding_model="hash-test-embedder", min_relevance=0.2),
    )


@pytest.fixture(scope="session")
def template(settings: Settings) -> Iterator[str]:
    name = f"tz_template_{uuid4().hex[:8]}"
    rt = Runtime.open(settings, url_for(name))
    rt.index()
    rt.close()
    yield name
    admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def database_url(template: str) -> Iterator[str]:
    name = f"tz_test_{uuid4().hex[:8]}"
    admin(f"CREATE DATABASE {name} TEMPLATE {template}")
    yield url_for(name)
    admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def rt(settings: Settings, database_url: str) -> Iterator[Runtime]:
    runtime = Runtime.open(settings, database_url)
    yield runtime
    runtime.close()


@pytest.fixture
def pool(database_url: str) -> Iterator[Pool]:
    p = open_pool(database_url, max_size=4)
    yield p
    p.close()


ALICE = "QF0100"  # an ordinary employee with an active account
MIRA = "QF0013"  # her account is locked
TECHNICIAN = "QF0006"


@pytest.fixture
def make_ticket(rt: Runtime) -> Callable[..., int]:
    store = TicketStore(rt.pool)

    def make(
        body: str = "VPN keeps saying authentication failed since this morning.",
        *,
        subject: str = "VPN",
        who: str = ALICE,
        attachments: dict[str, str] | None = None,
    ) -> int:
        person = Directory(rt.pool).get(who)
        assert person is not None
        files = [NewAttachment(name=n, content=c) for n, c in (attachments or {}).items()]
        with rt.pool.connection() as conn:
            return store.create(
                conn,
                requester=person,
                contact_email=person.email,
                channel="portal",
                subject=subject,
                body=body,
                attachments=files,
            )

    return make


Login = Callable[[str], TestClient]


@pytest.fixture
def login(rt: Runtime) -> Iterator[Login]:
    clients = []

    def make(employee_id: str) -> TestClient:
        client = TestClient(create_app(rt))
        client.__enter__()
        clients.append(client)
        if employee_id:
            assert client.post("/api/login", json={"employee_id": employee_id}).status_code == 200
        return client

    yield make
    for c in clients:
        c.__exit__(None, None, None)
