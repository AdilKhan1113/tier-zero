from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import ALICE, MIRA, TECHNICIAN
from tests.fakes import ScriptedModel, call, draft, fact, say
from tests.test_graph import GOOD, locked_account_model, search, sms_code
from tierzero.agent.service import AgentService
from tierzero.automation import queue, tasks
from tierzero.automation.queue import claim, enqueue, fail, finish
from tierzero.automation.worker import Worker, list_automations, set_automation
from tierzero.db import now, one
from tierzero.mockdir.directory import Directory, Person
from tierzero.runtime import Runtime
from tierzero.tickets import mail
from tierzero.tickets.service import TicketError, TicketService
from tierzero.tickets.store import Ticket

LONDON = ZoneInfo("Europe/London")
MONDAY = datetime(2026, 12, 7, 9, tzinfo=LONDON)


@pytest.fixture
def tickets(rt: Runtime) -> TicketService:
    return TicketService(rt.pool)


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Any]]:
    """Collects outgoing mail. The real server is used in test_mailpit.py."""
    sent: list[Any] = []

    class Smtp:
        def __init__(self, *_: Any, **__: Any) -> None: ...
        def __enter__(self) -> Smtp:
            return self

        def __exit__(self, *_: object) -> None: ...
        def send_message(self, m: Any) -> None:
            sent.append(m)

    monkeypatch.setattr(mail.smtplib, "SMTP", Smtp)
    yield sent


def who(rt: Runtime, employee_id: str) -> Person:
    person = Directory(rt.pool).get(employee_id)
    assert person is not None
    return person


def get(tickets: TicketService, ticket_id: int) -> Ticket:
    found = tickets.store.get(ticket_id)
    assert found is not None
    return found


def worker(rt: Runtime, **script: Any) -> Worker:
    return Worker(rt, AgentService(rt, ScriptedModel(**script)))


def sql(rt: Runtime, statement: str, *params: Any) -> None:
    with rt.pool.connection() as conn:
        conn.execute(statement, params)  # type: ignore[arg-type]


def start_at(rt: Runtime, ticket_id: int, moment: datetime, **fields: Any) -> None:
    """Move a ticket into the past."""
    sql(rt, "UPDATE tickets SET created_at = %s WHERE id = %s", moment, ticket_id)
    for name, value in fields.items():
        sql(rt, f"UPDATE tickets SET {name} = %s WHERE id = %s", value, ticket_id)  # noqa: S608


# ---- queue ----


def test_the_same_key_makes_one_job(rt: Runtime) -> None:
    with rt.pool.connection() as conn:
        assert enqueue(conn, "run_agent", {"ticket_id": 1}, key="a")
        assert not enqueue(conn, "run_agent", {"ticket_id": 1}, key="a")


def test_two_jobs_for_one_ticket_wait_for_each_other(rt: Runtime) -> None:
    with rt.pool.connection() as conn:
        for key, ticket_id in (("a", 1), ("b", 1), ("c", 2)):
            enqueue(conn, "run_agent", {"ticket_id": ticket_id}, key=key)
    first, second = claim(rt.pool), claim(rt.pool)
    assert first is not None and second is not None
    assert (first.payload["ticket_id"], second.payload["ticket_id"]) == (1, 2)
    assert claim(rt.pool) is None
    finish(rt.pool, first)
    third = claim(rt.pool)
    assert third is not None and third.payload["ticket_id"] == 1


def test_failed_jobs_are_retried_later_and_then_given_up(rt: Runtime) -> None:
    with rt.pool.connection() as conn:
        enqueue(conn, "run_agent", {"ticket_id": 1})
    gave_up = []
    for _ in range(queue.MAX_ATTEMPTS):
        sql(rt, "UPDATE jobs SET run_at = now()")
        job = claim(rt.pool)
        assert job is not None
        gave_up.append(fail(rt.pool, job, "boom"))
        assert claim(rt.pool) is None  # not before its waiting time is over
    assert gave_up == [False, False, False, True]


def test_a_job_of_a_dead_worker_is_taken_over(rt: Runtime) -> None:
    with rt.pool.connection() as conn:
        enqueue(conn, "run_agent", {"ticket_id": 1})
    assert claim(rt.pool) is not None
    assert claim(rt.pool) is None
    sql(rt, "UPDATE jobs SET locked_at = now() - interval '11 minutes'")
    again = claim(rt.pool)
    assert again is not None and again.attempts == 2


# ---- the agent through the queue ----


def test_a_portal_ticket_is_answered(rt: Runtime, tickets: TicketService, outbox: list[Any]) -> None:
    w = worker(rt, tools=[search(), []], drafts=[draft("resolve", *GOOD)])
    ticket_id = tickets.submit(who(rt, ALICE), "VPN", "How do I install QuillConnect?")
    assert w.drain() == 1
    t = get(tickets, ticket_id)
    assert t.status == "resolved"
    assert t.first_response_at is not None
    assert outbox == []  # portal tickets are answered in the portal


def test_replies_before_the_answer_are_read_with_the_ticket(rt: Runtime, tickets: TicketService) -> None:
    w = worker(rt, drafts=[draft("clarify", say("Which app is it?"))])
    ada = who(rt, ALICE)
    ticket_id = tickets.submit(ada, "Help", "It fails.")
    tickets.employee_reply(ticket_id, ada, "I mean the VPN.")
    sql(rt, "UPDATE ticket_messages SET created_at = created_at - interval '1 second'")
    assert w.drain() == 2  # the second job sees that there's nothing left to do
    with rt.pool.connection() as conn:
        assert one(conn, "SELECT count(*) AS n FROM agent_runs")["n"] == 1
    assert get(tickets, ticket_id).status == "waiting_employee"


def test_reopening_goes_to_a_person_and_thanks_closes(rt: Runtime, tickets: TicketService) -> None:
    w = worker(rt, tools=[search(), []], drafts=[draft("resolve", *GOOD)])
    ada = who(rt, ALICE)
    good, bad = (tickets.submit(ada, "VPN", "How do I install QuillConnect?") for _ in range(2))
    w.drain()
    tickets.employee_reply(good, ada, "Thanks, it works now!")
    tickets.employee_reply(bad, ada, "I did that and it still fails.")
    assert (get(tickets, good).status, get(tickets, good).close_reason) == ("closed", "confirmed")
    t = get(tickets, bad)
    assert (t.status, t.resolved_at, t.first_response_at) == ("with_technician", None, None)
    assert w.drain() == 0  # the agent doesn't try a second time


def test_a_run_that_keeps_failing_goes_to_a_person(rt: Runtime, tickets: TicketService) -> None:
    w = worker(rt)

    def broken(_: int) -> None:
        raise RuntimeError("boom")

    w.agent.run = broken  # type: ignore[method-assign, assignment]
    ticket_id = tickets.submit(who(rt, ALICE), "VPN", "It fails.")
    for _ in range(queue.MAX_ATTEMPTS):
        sql(rt, "UPDATE jobs SET run_at = now()")
        assert w.work()
    t = get(tickets, ticket_id)
    assert (t.status, t.queue, t.decision) == ("with_technician", "Service Desk", "escalate")


def unlock_ticket(rt: Runtime, tickets: TicketService) -> tuple[Worker, int]:
    w = Worker(rt, AgentService(rt, locked_account_model()))
    ticket_id = tickets.submit(who(rt, MIRA), "VPN", "Authentication failed.")
    w.drain()
    assert get(tickets, ticket_id).status == "waiting_identity"
    return w, ticket_id


def test_an_unlock_from_ticket_to_answer(rt: Runtime, tickets: TicketService) -> None:
    w, ticket_id = unlock_ticket(rt, tickets)
    assert tickets.verify(ticket_id, who(rt, MIRA), sms_code(rt)) == "ok"
    w.drain()
    assert get(tickets, ticket_id).status == "waiting_approval"
    action = tickets.actions.open_for_ticket(ticket_id)
    assert action is not None
    tickets.decide(action.id, who(rt, TECHNICIAN), True, "Called back.")
    w.drain()
    assert get(tickets, ticket_id).status == "resolved"
    assert who(rt, MIRA).account_status == "active"
    assert "has been unlocked" in tickets.store.messages(ticket_id, internal=False)[-1].body


def test_only_the_owner_can_use_the_code(rt: Runtime, tickets: TicketService) -> None:
    _, ticket_id = unlock_ticket(rt, tickets)
    with pytest.raises(TicketError):
        tickets.verify(ticket_id, who(rt, ALICE), sms_code(rt))
    with pytest.raises(TicketError):
        tickets.new_code(ticket_id, who(rt, ALICE))
    assert tickets.new_code(ticket_id, who(rt, MIRA)) == "still valid"


def test_writing_back_instead_of_the_code_brings_a_person(rt: Runtime, tickets: TicketService) -> None:
    w, ticket_id = unlock_ticket(rt, tickets)
    tickets.employee_reply(ticket_id, who(rt, MIRA), "Thanks, will do.")
    assert get(tickets, ticket_id).status == "waiting_identity"
    tickets.employee_reply(ticket_id, who(rt, MIRA), "My phone is broken, I can't get the code.")
    w.drain()
    t = get(tickets, ticket_id)
    assert (t.status, t.queue) == ("with_technician", "Network")
    assert who(rt, MIRA).account_status == "locked"


def test_three_wrong_codes_go_to_security(rt: Runtime, tickets: TicketService) -> None:
    w, ticket_id = unlock_ticket(rt, tickets)
    assert [tickets.verify(ticket_id, who(rt, MIRA), "x") for _ in range(3)] == [
        "wrong",
        "wrong",
        "cancelled",
    ]
    w.drain()
    t = get(tickets, ticket_id)
    assert (t.status, t.queue) == ("with_technician", "Security")


# ---- technicians ----


def test_a_technician_answers_and_resolves(rt: Runtime, tickets: TicketService, outbox: list[Any]) -> None:
    w = worker(rt, drafts=[draft("escalate")])
    ticket_id = tickets.submit(who(rt, ALICE), "Badge", "My badge doesn't print.", channel="email")
    kofi = who(rt, TECHNICIAN)
    with pytest.raises(TicketError, match="with a technician"):
        tickets.resolve(ticket_id, kofi, "Done")
    w.drain()
    assert get(tickets, ticket_id).first_response_at is None  # "a person will answer" isn't an answer
    tickets.note(ticket_id, kofi, "Old queue?")
    tickets.technician_reply(ticket_id, kofi, "I'm on it.")
    t = get(tickets, ticket_id)
    assert t.first_response_at is not None and t.assigned_to == TECHNICIAN
    with pytest.raises(TicketError, match="what solved it"):
        tickets.resolve(ticket_id, kofi, " ")
    with pytest.raises(TicketError, match="KB-999"):
        tickets.resolve(ticket_id, kofi, "Done", "KB-999")
    tickets.resolve(ticket_id, kofi, "Added the new queue.", "KB-041")
    assert get(tickets, ticket_id).status == "resolved"
    w.drain()
    assert len(outbox) == 2  # the hand-over and the technician's reply, but not the internal note
    assert "Old queue?" not in "".join(m.get_content() for m in outbox)


# ---- SLA ----


def test_sla_warnings_and_breaches_fire_on_schedule(
    rt: Runtime, tickets: TicketService, outbox: list[Any]
) -> None:
    w = worker(rt)
    ticket_id = tickets.submit(who(rt, ALICE), "VPN", "It fails.")
    sql(rt, "DELETE FROM jobs")
    start_at(rt, ticket_id, MONDAY, priority="P3", queue="Network", status="with_technician")

    def tick(hours: float) -> str:
        return tasks.sla_timers(rt.pool, rt.settings, MONDAY + timedelta(hours=hours))

    assert tick(2.99) == "0 warnings, 0 missed targets"
    assert tick(3) == "1 warnings, 0 missed targets"
    assert tick(3.5) == "0 warnings, 0 missed targets"  # once is enough
    assert tick(4.01) == "0 warnings, 1 missed targets"
    assert tick(4.5) == "0 warnings, 0 missed targets"
    w.drain()
    warning, missed = outbox
    assert warning["To"] == who(rt, "QF0009").email  # the lead of the Network queue
    assert "75% of its first response time" in warning["Subject"]
    assert missed["To"] == who(rt, tasks.IT_LEAD).email
    assert "SLA missed" in missed["Subject"]


def test_no_warning_while_we_wait_for_the_employee(rt: Runtime, tickets: TicketService) -> None:
    ticket_id = tickets.submit(who(rt, ALICE), "VPN", "It fails.")
    start_at(rt, ticket_id, MONDAY, priority="P2", status="waiting_employee", first_response_at=MONDAY)
    sql(rt, "UPDATE ticket_pauses SET started_at = %s", MONDAY + timedelta(hours=1))
    later = MONDAY + timedelta(days=4)
    assert tasks.sla_timers(rt.pool, rt.settings, later) == "0 warnings, 0 missed targets"


# ---- follow-ups ----


@pytest.fixture
def waiting(rt: Runtime, tickets: TicketService) -> int:
    ticket_id = tickets.submit(who(rt, ALICE), "Help", "It fails.", channel="email")
    worker(rt, drafts=[draft("clarify", say("Which app is it?"))]).agent.run(ticket_id)
    sql(rt, "DELETE FROM jobs")
    sql(rt, "UPDATE ticket_pauses SET started_at = %s", MONDAY)
    return ticket_id


def follow(rt: Runtime, days: float) -> str:
    return tasks.followups(rt.pool, rt.settings, MONDAY + timedelta(days=days))


def test_one_reminder_then_closed(
    rt: Runtime, tickets: TicketService, waiting: int, outbox: list[Any]
) -> None:
    assert follow(rt, 1.9).startswith("0 reminders, 0 closed")
    assert follow(rt, 2).startswith("1 reminders, 0 closed")
    assert follow(rt, 3).startswith("0 reminders, 0 closed")
    assert follow(rt, 4).startswith("0 reminders, 1 closed")
    assert follow(rt, 30).startswith("0 reminders, 0 closed")
    t = get(tickets, waiting)
    assert (t.status, t.close_reason) == ("closed", "no response")
    worker(rt).drain()
    assert ["still waiting" in outbox[0].get_content(), "now closed" in outbox[1].get_content()] == [True] * 2
    tickets.employee_reply(waiting, who(rt, ALICE), "Sorry, I was away. It's the VPN.")
    assert get(tickets, waiting).status == "with_technician"


def test_weekends_do_not_count(rt: Runtime, waiting: int) -> None:
    friday = MONDAY + timedelta(days=4)
    sql(rt, "UPDATE ticket_pauses SET started_at = %s", friday)
    assert follow(rt, 7).startswith("0 reminders")
    assert follow(rt, 8).startswith("1 reminders")


def test_an_answer_stops_the_follow_up(rt: Runtime, tickets: TicketService, waiting: int) -> None:
    tickets.employee_reply(waiting, who(rt, ALICE), "The VPN.")
    assert follow(rt, 30).startswith("0 reminders, 0 closed")


def test_closing_also_cancels_an_unconfirmed_change(rt: Runtime, tickets: TicketService) -> None:
    w, ticket_id = unlock_ticket(rt, tickets)
    sql(rt, "UPDATE ticket_pauses SET started_at = %s", MONDAY)
    follow(rt, 2)
    follow(rt, 4)
    assert get(tickets, ticket_id).status == "closed"
    assert tickets.actions.open_for_ticket(ticket_id) is None
    w.drain()
    assert w.agent.resume(ticket_id) is None
    assert get(tickets, ticket_id).status == "closed"


def test_the_agents_own_reminders_become_notes(rt: Runtime, tickets: TicketService) -> None:
    script = [[call("create_followup", days=2, note="Did the dock arrive?")], []]
    ticket_id = tickets.submit(who(rt, ALICE), "Dock", "It's broken.")
    w = worker(rt, tools=script, drafts=[draft("escalate")])
    w.drain()
    soon, later = now() + timedelta(days=1), now() + timedelta(days=3)
    assert tasks.followups(rt.pool, rt.settings, soon).endswith("0 notes for technicians")
    assert tasks.followups(rt.pool, rt.settings, later).endswith("1 notes for technicians")
    last = tickets.store.messages(ticket_id)[-1]
    assert (last.body, last.internal) == ("Reminder: Did the dock arrive?", True)


# ---- digest ----


def test_the_daily_digest(rt: Runtime, tickets: TicketService, outbox: list[Any]) -> None:
    for days, decision, status in (
        (0, "resolve", "resolved"),
        (0, "resolve", "with_technician"),  # reopened, so it doesn't count as solved
        (0, "refuse", "with_technician"),
        (-7, "resolve", "resolved"),  # last week
    ):
        t = tickets.submit(who(rt, ALICE), "VPN", "It fails.")
        moment = MONDAY + timedelta(days=days)
        start_at(rt, t, moment, decision=decision, status=status, category="network")
    sql(rt, "DELETE FROM jobs")
    tuesday = MONDAY + timedelta(days=1)

    def digest(moment: datetime) -> str:
        return tasks.daily_digest(rt.pool, rt.settings, moment)

    assert digest(tuesday.replace(hour=7, minute=59)) == "not due"
    assert digest(tuesday) == "sent for 2026-12-08"
    assert digest(tuesday + timedelta(hours=3)) == "already sent today"
    assert digest(datetime(2026, 12, 12, 9, tzinfo=LONDON)) == "not due"  # Saturday
    worker(rt).drain()
    [m] = outbox
    text = m.get_content()
    assert m["To"] == who(rt, tasks.IT_LEAD).email
    assert m["Subject"] == "IT helpdesk summary, Tuesday 8 December"
    assert "New tickets:              3" in text
    assert "Solved without a person:  1 (33% of those handled)" in text
    assert "network (3)" in text
    assert "KB-031" in text  # flagged from the ticket history


# ---- pause switches and the timer ----


def test_a_paused_automation_does_nothing_and_loses_nothing(rt: Runtime, tickets: TicketService) -> None:
    kofi = who(rt, TECHNICIAN)
    for a in list_automations(rt.pool):
        set_automation(rt.pool, a.name, False, kofi)
    w = worker(rt, drafts=[draft("escalate")])
    ticket_id = tickets.submit(who(rt, ALICE), "VPN", "It fails.")
    assert w.tick() == {}
    assert w.drain() == 0
    set_automation(rt.pool, "agent", True, kofi)
    assert w.drain() == 1
    assert get(tickets, ticket_id).status == "with_technician"
    with rt.pool.connection() as conn:
        n = one(conn, "SELECT count(*) AS n FROM audit_log WHERE event LIKE 'automation_%%'")["n"]
    assert n == len(list_automations(rt.pool)) + 1


def test_the_timer_runs_what_is_due_and_survives_errors(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise ConnectionRefusedError

    monkeypatch.setattr(mail.poplib, "POP3", refuse)
    w = worker(rt)
    results = w.tick(MONDAY)
    assert set(results) == {"email_intake", "sla_timers", "followups", "daily_digest", "staleness"}
    assert results["email_intake"] == "Failed: ConnectionRefusedError"
    assert w.tick(MONDAY) == {}  # nothing is due again yet
    shown = {a.name: a.last_result for a in list_automations(rt.pool)}
    assert shown["email_intake"] == "Failed: ConnectionRefusedError"


def test_email_answers_list_their_sources(rt: Runtime, tickets: TicketService, outbox: list[Any]) -> None:
    w = worker(rt, tools=[search(), []], drafts=[draft("resolve", *GOOD, fact("It's new.", "KB-032 §1"))])
    ticket_id = tickets.submit(who(rt, ALICE), "VPN", "How do I install QuillConnect?", channel="email")
    w.drain()
    [m] = outbox
    assert m["Subject"] == f"[TZ-{ticket_id}] VPN"
    text = m.get_content()
    assert "1. Open Company Portal from the Start menu. [KB-032 §1]" in text
    assert "/kb/KB-032" in text
    assert f"/tickets/{ticket_id}" in text
