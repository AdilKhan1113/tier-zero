"""The email story against a real Mailpit server: `docker compose up mailpit`. CI always runs it."""

from __future__ import annotations

import os
import smtplib
import socket
import threading
import time
from email.message import EmailMessage
from uuid import uuid4

import httpx
import pytest

from tests.conftest import ALICE
from tests.fakes import ScriptedModel, draft
from tests.test_graph import GOOD, search
from tierzero.agent.service import AgentService
from tierzero.automation.worker import Worker
from tierzero.config import MailSettings
from tierzero.mockdir.directory import Directory
from tierzero.runtime import Runtime

API = "http://localhost:8025/api/v1"


@pytest.fixture
def mailpit(rt: Runtime) -> MailSettings:
    try:
        socket.create_connection(("localhost", 1110), timeout=1).close()
    except OSError:
        if os.environ.get("CI"):
            raise
        pytest.skip("Mailpit isn't running")
    # Tests share the server, so each one has its own helpdesk address.
    settings = MailSettings(address=f"desk-{uuid4().hex[:8]}@quillhaven.example")
    rt.settings = rt.settings.model_copy(update={"mail": settings})
    return settings


def test_email_in_answer_out(rt: Runtime, mailpit: MailSettings) -> None:
    ada = Directory(rt.pool).get(ALICE)
    assert ada is not None
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = ada.email, mailpit.address, "VPN client"
    m["Message-ID"] = f"<{uuid4().hex}@quillhaven.example>"
    m.set_content("How do I install QuillConnect?")
    with smtplib.SMTP("localhost", 1025) as smtp:
        smtp.send_message(m)

    model = ScriptedModel(tools=[search(), []], drafts=[draft("resolve", *GOOD)])
    worker = Worker(rt, AgentService(rt, model))
    stop = threading.Event()
    thread = threading.Thread(target=worker.run_forever, args=(stop,))
    thread.start()
    found: list[dict[str, str]] = []
    try:
        for _ in range(100):
            with httpx.Client(trust_env=False) as http:
                query = f'from:"{mailpit.address}" to:"{ada.email}"'  # not the daily summary
                found = http.get(f"{API}/search", params={"query": query}).json()["messages"]
                if found:
                    reply = http.get(f"{API}/message/{found[0]['ID']}").json()
                    headers = http.get(f"{API}/message/{found[0]['ID']}/headers").json()
                    break
            time.sleep(0.2)
    finally:
        stop.set()
        thread.join()
    assert len(found) == 1
    assert reply["To"][0]["Address"] == ada.email
    assert reply["Subject"].endswith("VPN client") and reply["Subject"].startswith("[TZ-")
    assert "1. Open Company Portal from the Start menu. [KB-032 §1]" in reply["Text"]
    assert headers["In-Reply-To"] == [m["Message-ID"]]
