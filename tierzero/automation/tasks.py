"""The automations that run on a timer. Each one is safe to run twice, and takes the time as an argument so that
tests can move the clock."""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from tierzero.automation.queue import enqueue
from tierzero.config import Settings
from tierzero.db import Conn, Pool, one
from tierzero.learning.staleness import record_outcome
from tierzero.safety.actions import ActionService
from tierzero.safety.audit import audit
from tierzero.tickets import mail
from tierzero.tickets.service import TicketService, used_articles
from tierzero.tickets.sla import OPENS, WORKING_DAY, Clock, clocks, working_time
from tierzero.tickets.store import Ticket, TicketStore, token

log = logging.getLogger("tierzero.automation")
IT_LEAD = "QF0005"
QUEUE_LEADS = {
    "Accounts": "QF0006",
    "Network": "QF0009",
    "Devices": "QF0010",
    "M365": "QF0011",
    "Security": "QF0012",
}
REMIND_AFTER = 2 * WORKING_DAY
CLOSE_RESOLVED_AFTER = 5 * WORKING_DAY


def notify(conn: Conn, key: str, employee_id: str, subject: str, body: str) -> None:
    """Queue an email to someone in IT. It's sent if the surrounding transaction commits."""
    to = one(conn, "SELECT email FROM directory WHERE employee_id = %s", (employee_id,))["email"]
    enqueue(
        conn, "send_notice", {"key": key, "to": to, "subject": subject, "body": body}, key=f"notice:{key}"
    )


# ---- email intake ----


def email_intake(pool: Pool, settings: Settings, now: datetime) -> str:
    if not settings.mail.enabled:
        return "Email is switched off here"
    tickets = TicketService(pool)
    handled = 0
    for uid, raw in mail.fetch_new(pool, settings.mail):
        try:
            outcome = tickets.receive(mail.parse(raw), settings.mail.address)
        except (ValueError, LookupError, TypeError, AttributeError) as e:
            # One broken message must not block the mailbox. It can still be read in Mailpit.
            log.warning("email %s couldn't be read: %s", uid, type(e).__name__)
            outcome = "unreadable"
        with pool.connection() as conn:
            conn.execute("INSERT INTO pop3_seen VALUES (%s) ON CONFLICT DO NOTHING", (uid,))
        handled += outcome != "not for us"
    return f"{handled} new emails"


# ---- service levels ----


def ticket_clocks(conn: Conn, ticket: Ticket, now: datetime, zone: ZoneInfo) -> list[Clock]:
    if ticket.priority is None:
        return []
    rows = conn.execute(
        "SELECT started_at, ended_at FROM ticket_pauses WHERE ticket_id = %s ORDER BY started_at",
        (ticket.id,),
    ).fetchall()
    return clocks(
        ticket.priority,
        ticket.created_at,
        ticket.first_response_at,
        ticket.resolved_at,
        [(r["started_at"], r["ended_at"]) for r in rows],
        now,
        zone,
    )


def sla_timers(pool: Pool, settings: Settings, now: datetime) -> str:
    """Warn the queue's lead at 75% of a target, and tell the IT lead when one is missed. Once each."""
    zone = ZoneInfo(settings.timezone)
    counts = {"warning": 0, "breach": 0}
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM tickets WHERE status <> 'closed' AND priority IS NOT NULL ORDER BY id"
        ).fetchall()
        for row in rows:
            ticket = Ticket(**row)
            for clock in ticket_clocks(conn, ticket, now, zone):
                event = {"warning": "warning", "breached": "breach"}.get(clock.state)
                if event is None:
                    continue
                with conn.transaction():
                    fresh = conn.execute(
                        "INSERT INTO sla_events (ticket_id, target, event, at) VALUES (%s, %s, %s, %s) "
                        "ON CONFLICT DO NOTHING",
                        (ticket.id, clock.target, event, now),
                    ).rowcount
                    if fresh:
                        counts[event] += 1
                        _tell_lead(conn, settings, ticket, clock, event)
    return f"{counts['warning']} warnings, {counts['breach']} missed targets"


def _tell_lead(conn: Conn, settings: Settings, ticket: Ticket, clock: Clock, event: str) -> None:
    what = "first response" if clock.target == "respond" else "resolution"
    lead = QUEUE_LEADS.get(ticket.queue or "", IT_LEAD) if event == "warning" else IT_LEAD
    if event == "warning":
        subject = f"SLA warning: {token(ticket.id)} has used {clock.used:.0%} of its {what} time"
    else:
        subject = f"SLA missed: {token(ticket.id)}, {what}"
    body = (
        f"{token(ticket.id)} · {ticket.priority} · {ticket.queue or 'Service Desk'}\n"
        f"Subject: {ticket.subject}\n\n{settings.portal_url}/console/tickets/{ticket.id}\n"
    )
    notify(conn, f"sla-{ticket.id}-{clock.target}-{event}", lead, subject, body)


# ---- waiting for an answer ----


def followups(pool: Pool, settings: Settings, now: datetime) -> str:
    """One reminder after two working days of silence, and two working days later the ticket is closed."""
    zone = ZoneInfo(settings.timezone)
    store = TicketStore(pool)
    reminded = closed = 0
    with pool.connection() as conn, conn.transaction():
        rows = conn.execute(
            "SELECT t.*, p.started_at, p.reminded_at FROM tickets t "
            "JOIN ticket_pauses p ON p.ticket_id = t.id AND p.ended_at IS NULL "
            "WHERE t.status IN ('waiting_employee', 'waiting_identity', 'resolved') ORDER BY t.id FOR UPDATE OF t"
        ).fetchall()
        for row in rows:
            ticket = Ticket(**row)
            since = row["reminded_at"] or row["started_at"]
            silent = working_time(since, now, zone)
            if ticket.status == "resolved":
                if silent >= CLOSE_RESOLVED_AFTER:
                    # Nobody came back, so the answer held.
                    record_outcome(conn, token(ticket.id), used_articles(conn, ticket), helped=True)
                    _close(conn, store, ticket, "resolved", now)
                    closed += 1
            elif silent >= REMIND_AFTER and row["reminded_at"] is None:
                text = (
                    "We're still waiting for your answer on this ticket. Reply here if you still need help. "
                    "Otherwise we'll close it in 2 working days."
                )
                message_id = store.add_message(conn, ticket.id, "system", text)
                TicketService.mail_out(conn, ticket, message_id)
                conn.execute(
                    "UPDATE ticket_pauses SET reminded_at = %s WHERE ticket_id = %s AND ended_at IS NULL",
                    (now, ticket.id),
                )
                reminded += 1
            elif silent >= REMIND_AFTER:
                text = "We haven't heard from you, so this ticket is now closed. Reply here to open it again."
                message_id = store.add_message(conn, ticket.id, "system", text)
                TicketService.mail_out(conn, ticket, message_id)
                _close(conn, store, ticket, "no response", now)
                closed += 1
    return f"{reminded} reminders, {closed} closed, {_due_notes(pool, store, now)} notes for technicians"


def _close(conn: Conn, store: TicketStore, ticket: Ticket, reason: str, now: datetime) -> None:
    ActionService(store.pool).cancel_open(conn, ticket.id, "the ticket was closed without an answer")
    conn.execute(
        "UPDATE agent_runs SET status = 'done', finished_at = now() WHERE ticket_id = %s AND status = 'waiting'",
        (ticket.id,),
    )
    store.update(conn, ticket.id, status="closed", close_reason=reason, closed_at=now)
    audit(conn, "system", "ticket_closed", ticket_id=ticket.id, reason=reason)


def _due_notes(pool: Pool, store: TicketStore, now: datetime) -> int:
    """Reminders the agent set for the IT team."""
    with pool.connection() as conn, conn.transaction():
        rows = conn.execute(
            "UPDATE followups SET status = 'done' WHERE status = 'pending' AND due_at <= %s RETURNING ticket_id, note",
            (now,),
        ).fetchall()
        for r in rows:
            store.add_message(conn, r["ticket_id"], "system", f"Reminder: {r['note']}", internal=True)
    return len(rows)


# ---- daily digest ----


def daily_digest(pool: Pool, settings: Settings, now: datetime) -> str:
    """A summary for the IT lead, once per working day from 08:00, covering the time since the last one."""
    zone = ZoneInfo(settings.timezone)
    local = now.astimezone(zone)
    if local.weekday() >= 5 or local.time() < OPENS:
        return "not due"
    day = local.date()
    until = datetime.combine(day, OPENS, zone)
    with pool.connection() as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(727004)")
        if conn.execute("SELECT 1 FROM digests WHERE day = %s", (day,)).fetchone():
            return "already sent today"
        last = conn.execute("SELECT max(until) AS until FROM digests").fetchone()
        since = last["until"] if last and last["until"] else _previous_working_day(until)
        content = digest_content(conn, since, until)
        conn.execute(
            "INSERT INTO digests (day, since, until, content) VALUES (%s, %s, %s, %s)",
            (day, since, until, Jsonb(content)),
        )
        subject = f"IT helpdesk summary, {day:%A} {day.day} {day:%B}"
        notify(
            conn, f"digest-{day}", IT_LEAD, subject, digest_text(content, since.astimezone(zone), settings)
        )
    return f"sent for {day}"


def _previous_working_day(moment: datetime) -> datetime:
    day = moment.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime.combine(day, time(moment.hour), moment.tzinfo)


def digest_content(conn: Conn, since: datetime, until: datetime) -> dict[str, Any]:
    period = {"since": since, "until": until}
    totals = one(
        conn,
        """
        SELECT count(*) AS tickets,
               count(*) FILTER (WHERE decision IS NOT NULL) AS handled,
               count(*) FILTER (WHERE decision = 'resolve' AND status IN ('resolved', 'closed')) AS auto_resolved,
               count(*) FILTER (WHERE decision = 'escalate' OR (decision = 'resolve'
                                AND status = 'with_technician')) AS escalated,
               count(*) FILTER (WHERE decision = 'refuse') AS refused
        FROM tickets WHERE created_at >= %(since)s AND created_at < %(until)s
        """,
        period,
    )
    missed = one(
        conn,
        "SELECT count(*) AS n FROM sla_events WHERE event = 'breach' AND at >= %(since)s AND at < %(until)s",
        period,
    )["n"]
    categories = conn.execute(
        "SELECT category, count(*) AS n FROM tickets WHERE category IS NOT NULL "
        "AND created_at >= %(since)s AND created_at < %(until)s GROUP BY category ORDER BY n DESC, category LIMIT 3",
        period,
    ).fetchall()
    flagged = conn.execute(
        "SELECT a.id, a.title FROM article_health h JOIN kb_articles a ON a.id = h.article_id "
        "WHERE h.flagged ORDER BY a.id"
    ).fetchall()
    return {
        **totals,
        "missed_targets": missed,
        "top_categories": [[r["category"], r["n"]] for r in categories],
        "flagged_articles": [[r["id"], r["title"]] for r in flagged],
        "drafts_waiting": one(conn, "SELECT count(*) AS n FROM kb_drafts WHERE status = 'pending'")["n"],
    }


def digest_text(c: dict[str, Any], since: datetime, settings: Settings) -> str:
    share = f" ({c['auto_resolved'] / c['handled']:.0%} of those handled)" if c["handled"] else ""
    top = ", ".join(f"{name} ({n})" for name, n in c["top_categories"]) or "none"
    flagged = "".join(f"\n  {i} {title}" for i, title in c["flagged_articles"]) or " none"
    return (
        f"Since {since:%A %H:%M}:\n\n"
        f"New tickets:              {c['tickets']}\n"
        f"Handled by the assistant: {c['handled']}\n"
        f"Solved without a person:  {c['auto_resolved']}{share}\n"
        f"Passed to a person:       {c['escalated']}\n"
        f"Refused as suspicious:    {c['refused']}\n"
        f"Missed targets:           {c['missed_targets']}\n"
        f"Top categories:           {top}\n"
        f"Article drafts waiting:   {c['drafts_waiting']}\n"
        f"Articles that keep failing:{flagged}\n\n"
        f"{settings.portal_url}/console/metrics\n"
    )
