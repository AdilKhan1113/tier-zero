"""Tickets, their messages and attachments."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from tierzero.db import Conn, Pool, one
from tierzero.mockdir.directory import Person

Author = Literal["employee", "agent", "technician", "system"]
Channel = Literal["portal", "email", "cli", "eval"]
OPEN = ("new", "working", "waiting_employee", "waiting_identity", "waiting_approval", "with_technician")
TOKEN = re.compile(r"\[\s*TZ-(\d{1,9})\s*\]", re.IGNORECASE)


def token(ticket_id: int) -> str:
    return f"TZ-{ticket_id}"


def find_token(subject: str) -> int | None:
    """The ticket number in an email subject like "Re: [TZ-1042] VPN"."""
    match = TOKEN.search(subject)
    return int(match.group(1)) if match else None


class Ticket(BaseModel):
    id: int
    requester_id: str | None
    contact_email: str
    channel: Channel
    subject: str
    body: str
    status: str
    category: str | None
    priority: str | None
    system: str | None
    queue: str | None
    decision: str | None
    decision_reason: str | None
    risk: str
    risk_reasons: list[str]
    assigned_to: str | None
    close_reason: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    closed_at: datetime | None
    first_response_at: datetime | None
    resolution: str | None
    resolved_by: str | None
    linked_article: str | None


class Message(BaseModel):
    id: int
    ticket_id: int
    author: Author
    author_id: str | None
    body: str
    internal: bool
    created_at: datetime


class NewAttachment(BaseModel):
    name: str
    content: str


class TicketStore:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool

    def create(
        self,
        conn: Conn,
        *,
        requester: Person | None,
        contact_email: str,
        channel: Channel,
        subject: str,
        body: str,
        attachments: list[NewAttachment] | None = None,
    ) -> int:
        """Create a ticket. Runs in the caller's transaction, so the job that handles it is queued with it."""
        ticket_id: int = one(
            conn,
            "INSERT INTO tickets (requester_id, contact_email, channel, subject, body) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (
                requester.employee_id if requester else None,
                contact_email,
                channel,
                subject[:200],
                body[:20000],
            ),
        )["id"]
        for a in attachments or []:
            self.attach(conn, ticket_id, a)
        return ticket_id

    @staticmethod
    def attach(conn: Conn, ticket_id: int, a: NewAttachment) -> None:
        # Postgres text can't hold a NUL byte, and file names are only ever shown as text.
        name = re.sub(r"[^\w.() -]", "_", a.name)[:120] or "attachment"
        conn.execute(
            "INSERT INTO attachments (ticket_id, name, content) VALUES (%s, %s, %s)",
            (ticket_id, name, a.content.replace("\x00", "")),
        )

    def get(self, ticket_id: int) -> Ticket | None:
        with self.pool.connection() as conn:
            row = conn.execute("SELECT * FROM tickets WHERE id = %s", (ticket_id,)).fetchone()
        return Ticket(**row) if row else None

    def messages(self, ticket_id: int, *, internal: bool = True) -> list[Message]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM ticket_messages WHERE ticket_id = %s AND (%s OR NOT internal) ORDER BY id",
                (ticket_id, internal),
            ).fetchall()
        return [Message(**r) for r in rows]

    def attachments(self, ticket_id: int) -> list[NewAttachment]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT name, content FROM attachments WHERE ticket_id = %s ORDER BY id", (ticket_id,)
            ).fetchall()
        return [NewAttachment(**r) for r in rows]

    @staticmethod
    def add_message(
        conn: Conn,
        ticket_id: int,
        author: Author,
        body: str,
        *,
        author_id: str | None = None,
        internal: bool = False,
    ) -> int:
        row = one(
            conn,
            "INSERT INTO ticket_messages (ticket_id, author, author_id, body, internal) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (ticket_id, author, author_id, body, internal),
        )
        conn.execute("UPDATE tickets SET updated_at = now() WHERE id = %s", (ticket_id,))
        message_id: int = row["id"]
        return message_id

    @staticmethod
    def update(conn: Conn, ticket_id: int, **fields: Any) -> None:
        """Set columns by name. The names come from our own code, never from a request."""
        sets = ", ".join(f"{name} = %({name})s" for name in fields)
        conn.execute(
            f"UPDATE tickets SET {sets}, updated_at = now() WHERE id = %(ticket_id)s",  # noqa: S608
            {**fields, "ticket_id": ticket_id},
        )
