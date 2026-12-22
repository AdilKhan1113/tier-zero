"""The online demo: all visitors share one copy, and anyone can start over."""

from __future__ import annotations

import time
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.conftest import MIRA, TECHNICIAN, admin, url_for
from tierzero import online as module
from tierzero.api.app import create_app
from tierzero.automation.worker import Worker
from tierzero.config import Settings
from tierzero.db import now
from tierzero.mockdir.directory import Directory
from tierzero.online import Online
from tierzero.tickets import mail

NAME = f"tz_online_{time.time_ns()}"


def copies() -> list[str]:
    with psycopg.connect(url_for("postgres")) as conn:
        rows = conn.execute(
            "SELECT datname FROM pg_database WHERE starts_with(datname, %s) ORDER BY 1",
            (f"{NAME}_visitors_",),
        )
        return [r[0] for r in rows]


@pytest.fixture(scope="module")
def prepared(settings: Settings) -> Iterator[Settings]:
    with_key = settings.model.model_copy(update={"provider": "google"})
    s = settings.model_copy(
        update={"database_url": url_for(NAME), "model": with_key, "source_url": "https://code"}
    )
    Online(s).prepare()
    yield s
    for name in [f"{NAME}_prepared", *copies()]:
        admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def demo(prepared: Settings) -> Iterator[tuple[Online, TestClient]]:
    online = Online(prepared, grace=0)
    with TestClient(create_app(online=online)) as client:
        yield online, client
    assert copies() == []


def sign_in(client: TestClient, who: str) -> None:
    assert client.post("/api/login", json={"employee_id": who}).status_code == 200


def wait(check: object, seconds: float = 20) -> None:
    end = time.monotonic() + seconds
    while not check():  # type: ignore[operator]
        assert time.monotonic() < end, "took too long"
        time.sleep(0.1)


def test_a_visitor_plays_the_story_and_the_next_one_starts_over(demo: tuple[Online, TestClient]) -> None:
    online, client = demo
    assert client.get("/api/demo/online").json() == {"used": False, "source": "https://code"}
    before = online.rt

    sign_in(client, MIRA)
    text = {"subject": "VPN", "body": "VPN keeps saying authentication failed since this morning."}
    ticket = client.post("/api/tickets", json=text).json()["id"]
    wait(
        lambda: len(client.get(f"/api/tickets/{ticket}").json()["messages"]) > 0
    )  # the worker runs in here too
    assert client.get("/api/demo/online").json()["used"]

    assert client.post("/api/demo/start-over").json() == {"ok": True}
    assert online.rt is not before
    assert client.get("/api/demo/online").json()["used"] is False
    assert client.get("/api/tickets").json() == []  # still signed in, and the ticket is gone
    person = Directory(online.rt.pool).get(MIRA)
    assert person and person.account_status == "locked"
    wait(lambda: len(copies()) == 1)  # the used copy is thrown away

    # Not twice in a row, so nobody can keep the server busy with this.
    refused = client.post("/api/demo/start-over")
    assert refused.status_code == 409 and "half a minute" in refused.json()["detail"]


def test_it_works_without_a_mail_server(demo: tuple[Online, TestClient]) -> None:
    online, _ = demo
    worker = Worker(online.rt)
    assert worker.tasks["email_intake"](now()) == "Email is switched off here"
    message = mail.notice(online.settings.mail, "test", "it@quillhaven.example", "Late", "A ticket is late.")
    assert mail.send(online.rt.pool, online.settings.mail, message, None) is False


def test_only_the_rules_answer_even_if_there_is_a_key(demo: tuple[Online, TestClient]) -> None:
    online, client = demo
    with online.rt.pool.connection() as conn:
        assert online._current().filled.wait(20)
        rows = conn.execute("SELECT DISTINCT model FROM agent_runs").fetchall()
    assert [r["model"] for r in rows] == ["rule-based baseline (no LLM)"]
    assert client.get("/api/demo/shared-key").json() is None


def test_a_full_demo_takes_no_more_text(
    demo: tuple[Online, TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    online, client = demo
    assert online._current().filled.wait(20)
    monkeypatch.setattr(module, "MAX_TICKETS", 3)
    sign_in(client, MIRA)
    answer = client.post("/api/tickets", json={"subject": "VPN", "body": "It doesn't work."})
    assert answer.status_code == 409 and "Start over" in answer.json()["detail"]


def test_leftovers_of_a_killed_process_are_removed(prepared: Settings) -> None:
    admin(f"CREATE DATABASE {NAME}_visitors_1")
    online = Online(prepared, grace=0)
    online.start()
    assert f"{NAME}_visitors_1" not in copies()
    online.close()


def test_on_your_own_machine_there_is_nothing_to_start_over(login: object) -> None:
    client = login(TECHNICIAN)  # type: ignore[operator]
    assert client.get("/api/demo/online").json() is None
    assert client.post("/api/demo/start-over").status_code == 404


def test_the_cookie_only_travels_encrypted_when_the_page_does(prepared: Settings) -> None:
    online = Online(prepared.model_copy(update={"portal_url": "https://demo.example"}), grace=0)
    with TestClient(create_app(online=online)) as client:
        cookie = client.post("/api/login", json={"employee_id": MIRA}).headers["set-cookie"]
    assert "Secure" in cookie
