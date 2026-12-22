from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import ALICE, MIRA, TECHNICIAN
from tests.fakes import ScriptedModel, draft
from tests.test_graph import GOOD, locked_account_model, search, sms_code
from tierzero.agent.service import AgentService
from tierzero.api import auth
from tierzero.api.app import create_app
from tierzero.api.portal import without_overlap
from tierzero.automation.worker import Worker
from tierzero.config import ROOT
from tierzero.demo import EMAILS, seed_demo
from tierzero.mockdir.directory import Directory
from tierzero.runtime import Runtime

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


def worker(rt: Runtime, model: ScriptedModel | None = None) -> Worker:
    good = ScriptedModel(tools=[search(), []], drafts=[draft("resolve", *GOOD)])
    return Worker(rt, AgentService(rt, model or good))


def submit(client: TestClient, **more: Any) -> int:
    body = {"subject": "VPN", "body": "How do I install QuillConnect?"} | more
    r = client.post("/api/tickets", json=body)
    assert r.status_code == 201
    ticket_id: int = r.json()["id"]
    return ticket_id


# ---- signing in ----


def test_signing_in_and_out(login: Login) -> None:
    c = login("")
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/login", json={"employee_id": "QF9999"}).status_code == 404
    me = c.post("/api/login", json={"employee_id": " qf0100 "}).json()
    assert (me["employee_id"], me["is_staff"]) == (ALICE, False)
    assert c.get("/api/me").json() == me
    c.post("/api/logout")
    assert c.get("/api/me").status_code == 401


def test_a_forged_or_old_cookie_is_worthless(rt: Runtime, login: Login) -> None:
    secret = rt.settings.session_secret
    good = auth.issue(secret, ALICE)
    assert auth.read(secret, good) == ALICE
    assert auth.read(secret, good.replace(ALICE, TECHNICIAN)) is None
    assert auth.read("another secret", good) is None
    assert auth.read(secret, auth.issue(secret, ALICE, at=time.time() - 13 * 3600)) is None
    for nonsense in ("", "x", "a.b.c", "..."):
        assert auth.read(secret, nonsense) is None
    c = login("")
    c.cookies.set(auth.COOKIE, good.replace(ALICE, TECHNICIAN))
    assert c.get("/api/me").status_code == 401


def test_a_disabled_account_cannot_sign_in(rt: Runtime, login: Login) -> None:
    with rt.pool.connection() as conn:
        row = conn.execute(
            "SELECT employee_id FROM directory WHERE account_status = 'disabled' LIMIT 1"
        ).fetchone()
    assert row is not None
    r = login("").post("/api/login", json={"employee_id": row["employee_id"]})
    assert r.status_code == 404


def test_the_demo_people_exist(login: Login) -> None:
    people = login("").get("/api/demo/people").json()
    assert [p["employee_id"] for p in people][:2] == [MIRA, ALICE]
    assert len(people) == 5


# ---- employees see only their own things ----


def test_nobody_reads_or_touches_someone_elses_ticket(rt: Runtime, login: Login) -> None:
    ada, mira = login(ALICE), login(MIRA)
    ticket_id = submit(ada)
    missing = mira.get("/api/tickets/99999")
    requests = [
        mira.get(f"/api/tickets/{ticket_id}"),
        mira.post(f"/api/tickets/{ticket_id}/messages", json={"body": "Hello"}),
        mira.post(f"/api/tickets/{ticket_id}/code", json={"code": "123456"}),
        mira.post(f"/api/tickets/{ticket_id}/new-code"),
    ]
    for r in requests:
        # The same answer as for a number that doesn't exist, so guessing tells nothing.
        assert (r.status_code, r.json()) == (404, missing.json())
    assert mira.get("/api/tickets").json() == []
    assert ada.get(f"/api/tickets/{ticket_id}").json()["messages"] == []
    assert login("").get(f"/api/tickets/{ticket_id}").status_code == 401


def console_routes() -> list[tuple[str, str]]:
    from fastapi.routing import APIRoute

    from tierzero.api.console import router

    return [(m, r.path) for r in router.routes if isinstance(r, APIRoute) for m in r.methods]


@pytest.mark.parametrize(("method", "path"), console_routes())
def test_the_console_is_closed_to_employees(login: Login, method: str, path: str) -> None:
    url = path.format(ticket_id=1, action_id=1, draft_id=1, article_id="KB-001", name="agent")
    assert login(ALICE).request(method, url, json={}).status_code == 403
    assert login("").request(method, url, json={}).status_code == 401


def test_internal_notes_and_technician_articles_stay_internal(rt: Runtime, login: Login) -> None:
    ada, kofi = login(ALICE), login(TECHNICIAN)
    ticket_id = submit(ada)
    worker(rt).drain()
    kofi.post(f"/api/console/tickets/{ticket_id}/note", json={"body": "Difficult customer."})
    text = ada.get(f"/api/tickets/{ticket_id}").text
    assert "Difficult customer" not in text
    assert "A note." not in text  # the agent's own internal note
    assert "Difficult customer" in kofi.get(f"/api/console/tickets/{ticket_id}").text
    assert ada.get("/api/kb/KB-007").status_code == 404
    assert kofi.get("/api/kb/KB-007").status_code == 200


def test_the_phone_shows_only_your_own_codes(rt: Runtime, login: Login) -> None:
    mira = login(MIRA)
    submit(mira)
    worker(rt, locked_account_model()).drain()
    assert "one-time code" in mira.get("/api/phone").json()[0]["body"]
    assert login(ALICE).get("/api/phone").json() == []


# ---- the demo story through the API ----


def test_the_demo_story(rt: Runtime, login: Login) -> None:
    mira, kofi = login(MIRA), login(TECHNICIAN)
    ticket_id = submit(mira, body="VPN keeps saying authentication failed since this morning.")
    w = worker(rt, locked_account_model())
    w.drain()
    assert mira.get(f"/api/tickets/{ticket_id}").json()["status"] == "waiting_identity"
    assert kofi.get("/api/console/approvals").json()["waiting"] == []
    wrong = mira.post(f"/api/tickets/{ticket_id}/code", json={"code": "nope"}).json()
    assert wrong == {"result": "wrong"}
    assert mira.post(f"/api/tickets/{ticket_id}/new-code").json() == {"result": "still valid"}
    assert mira.post(f"/api/tickets/{ticket_id}/code", json={"code": sms_code(rt)}).json() == {"result": "ok"}
    w.drain()
    [item] = kofi.get("/api/console/approvals").json()["waiting"]
    assert (item["target"]["employee_id"], item["account_status"], item["failed_logins"]) == (
        MIRA,
        "locked",
        7,
    )
    url = f"/api/console/approvals/{item['action']['id']}"
    assert kofi.post(url, json={"approve": True, "comment": ""}).status_code == 409
    assert kofi.post(url, json={"approve": True, "comment": "Usual laptop."}).status_code == 200
    again = kofi.post(url, json={"approve": False, "comment": "Oops"})
    assert (again.status_code, again.json()["detail"]) == (409, "This request isn't waiting for approval.")
    w.drain()
    page = mira.get(f"/api/tickets/{ticket_id}").json()
    assert page["status"] == "resolved"
    assert "has been unlocked" in page["messages"][-1]["body"]
    ticket = kofi.get(f"/api/console/tickets/{ticket_id}").json()
    assert ticket["runs"][0]["trace"][-1]["node"] == "finalise"
    assert [a["event"] for a in ticket["audit"]].count("action_approved") == 1
    assert kofi.get("/api/console/approvals").json()["decided"][0]["action"]["comment"] == "Usual laptop."
    assert kofi.post("/api/console/approvals/999", json={"approve": True, "comment": "x"}).status_code == 404


# ---- the console ----


def test_working_on_a_ticket(rt: Runtime, login: Login) -> None:
    ada, kofi = login(ALICE), login(TECHNICIAN)
    log = {"name": "app.log", "content": "ERROR 41"}
    ticket_id = submit(ada, attachments=[log])
    base = f"/api/console/tickets/{ticket_id}"
    worker(rt, ScriptedModel(drafts=[draft("escalate")])).drain()
    page = kofi.get("/api/console/tickets").json()
    [row] = page["tickets"]
    assert (row["queue"], row["priority"], [c["target"] for c in row["clocks"]]) == (
        "Network",
        "P3",
        ["respond", "resolve"],
    )
    assert page["counts"] == {"Network": 1}
    assert kofi.get("/api/console/tickets", params={"queue": "M365"}).json()["tickets"] == []
    kofi.post(f"{base}/assign")
    kofi.post(f"{base}/reply", json={"body": "On it."})
    assert ada.get(f"/api/tickets/{ticket_id}").json()["messages"][-1]["body"].startswith("On it.")
    assert kofi.post(f"{base}/resolve", json={"resolution": ""}).status_code == 409
    done = {"resolution": "Installed the client again.", "article_id": "kb-032"}
    assert kofi.post(f"{base}/resolve", json=done).status_code == 200
    full = kofi.get(base).json()
    assert (full["ticket"]["linked_article"], full["attachments"]) == ("KB-032", [log])
    assert full["ticket"]["assigned_to"] == TECHNICIAN
    assert kofi.get("/api/console/tickets").json()["tickets"] == []
    assert len(kofi.get("/api/console/tickets", params={"status": "resolved"}).json()["tickets"]) == 1
    assert kofi.get("/api/console/tickets/999").status_code == 404


def test_replying_and_reopening(rt: Runtime, login: Login) -> None:
    ada = login(ALICE)
    ticket_id = submit(ada)
    worker(rt).drain()
    assert ada.post(f"/api/tickets/{ticket_id}/messages", json={"body": "Still broken."}).status_code == 201
    assert ada.get("/api/tickets").json()[0]["status"] == "with_technician"
    too_much = [{"name": "x", "content": "x"}] * 6
    assert (
        ada.post(
            f"/api/tickets/{ticket_id}/messages", json={"body": "x", "attachments": too_much}
        ).status_code
        == 422
    )


def test_knowledge_and_drafts(rt: Runtime, login: Login) -> None:
    assert seed_demo(rt) == 11
    assert seed_demo(rt) == 0
    kofi = login(TECHNICIAN)
    page = kofi.get("/api/console/knowledge").json()
    assert [a["id"] for a in page["articles"] if a["flagged"]] == ["KB-031", "KB-041"]
    assert page["articles"][0]["flagged"]
    [d] = page["drafts"]
    shown = kofi.get(f"/api/console/drafts/{d['id']}").json()
    assert "badge" in shown["body"] and "QF-FollowMe" in shown["resolution"]
    content = shown["draft"]["draft"]
    url = f"/api/console/drafts/{d['id']}"
    assert kofi.post(f"{url}/approve", json={"content": content}).status_code == 409  # still has a TODO
    assert kofi.post(f"{url}/approve", json={"content": content | {"category": "magic"}}).status_code == 422
    content["body"] = content["body"].replace("TODO: who to contact.", "Reply to the ticket.")
    assert kofi.post(f"{url}/approve", json={"content": content}).json() == {"article_id": "KB-901"}
    assert kofi.post(f"{url}/discard", json={"comment": "x"}).status_code == 409
    assert login(ALICE).get("/api/kb/KB-901").json()["source"] == "learned"
    review = {"retire": True, "comment": "Replaced by KB-032."}
    assert kofi.post("/api/console/articles/KB-031/review", json=review).status_code == 200
    assert kofi.get("/api/kb/KB-031").json()["retired"] is True


def test_metrics_and_switches(rt: Runtime, login: Login) -> None:
    seed_demo(rt)
    kofi = login(TECHNICIAN)
    m = kofi.get("/api/console/metrics").json()
    assert m["totals"]["tickets"] == 11
    assert m["runs"]["models"] == ["rule-based baseline (no LLM)"]
    assert len(m["runs"]["seconds"]) == 2
    switches = kofi.post("/api/console/automations/agent", json={"enabled": False}).json()
    assert {s["name"]: s["enabled"] for s in switches}["agent"] is False


# ---- pages ----


def test_articles_are_shown_in_citable_sections(login: Login) -> None:
    page = login(ALICE).get("/api/kb/KB-032").json()
    assert [s["number"] for s in page["sections"]] == list(range(1, len(page["sections"]) + 1))
    assert login(ALICE).get("/api/kb/KB-999").status_code == 404
    a, b = "One two three. This sentence is stored twice.", "This sentence is stored twice.\n\nNew text."
    assert without_overlap(a, b) == "New text."
    assert without_overlap(a, "Unrelated.") == "Unrelated."


def test_the_page_and_its_headers(rt: Runtime, tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>Tier Zero</title>")
    (tmp_path / "icon.svg").write_text("<svg/>")
    settings = rt.settings
    rt.settings = settings.model_copy(update={"web_dist": tmp_path})
    with TestClient(create_app(rt)) as c:
        assert c.get("/api/health").json() == {"status": "ok"}
        r = c.get("/console/tickets/1001")
        assert "Tier Zero" in r.text
        assert "default-src 'self'" in r.headers["Content-Security-Policy"]
        assert c.get("/icon.svg").text == "<svg/>"
        assert "Tier Zero" in c.get("/..%2f..%2fetc/passwd").text
        assert c.get("/api/nothing").status_code == 404


def test_the_web_app_knows_the_current_api(rt: Runtime) -> None:
    saved = json.loads((ROOT / "web/src/api/openapi.json").read_text(encoding="utf-8"))
    assert saved == create_app(rt).openapi(), "run scripts/export_openapi.py, then `npm run types` in web/"


def test_every_demo_person_is_in_the_directory(rt: Runtime) -> None:
    from tierzero.api.portal import DEMO_PEOPLE

    assert all(Directory(rt.pool).get(i) for i in [*DEMO_PEOPLE, *(e[0] for e in EMAILS.values())])
