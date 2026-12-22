"""What people can do with a ticket. The API, the mailbox and the command line all go through here."""

from __future__ import annotations

import re
from typing import Any

from tierzero.automation.queue import enqueue
from tierzero.db import Conn, Pool, one
from tierzero.learning.staleness import record_outcome
from tierzero.mockdir.directory import Directory, Person
from tierzero.safety.actions import Action, ActionService, SendResult, VerifyResult
from tierzero.safety.audit import audit
from tierzero.tickets.mail import Incoming
from tierzero.tickets.store import Channel, NewAttachment, Ticket, TicketStore, find_token, token

THANKS = re.compile(
    r"\b(thanks?|thank you|cheers|solved|fixed|works? (?:again|now)|working (?:again|now))\b", re.I
)
STILL_BROKEN = re.compile(r"\b(not|n't|still|again|but|however|no longer|another|\?)\b|\?", re.I)


class TicketError(Exception):
    """The request can't be carried out. The message is safe to show."""


def is_thanks(body: str) -> bool:
    """A short "thanks, it works now". Anything longer or doubtful goes to a person."""
    text = body.strip()
    if len(text.split()) > 25 or not THANKS.search(text):
        return False
    return not STILL_BROKEN.search(re.sub(r"works? again|working again", "", text, flags=re.I))


class TicketService:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool
        self.store = TicketStore(pool)
        self.directory = Directory(pool)
        self.actions = ActionService(pool)

    # ---- employees ----

    def submit(
        self,
        person: Person,
        subject: str,
        body: str,
        attachments: list[NewAttachment] | None = None,
        channel: Channel = "portal",
    ) -> int:
        with self.pool.connection() as conn, conn.transaction():
            return self._submit(conn, person, person.email, subject, body, attachments or [], channel)

    def _submit(
        self,
        conn: Conn,
        person: Person | None,
        address: str,
        subject: str,
        body: str,
        attachments: list[NewAttachment],
        channel: Channel,
    ) -> int:
        ticket_id = self.store.create(
            conn,
            requester=person,
            contact_email=address,
            channel=channel,
            subject=subject,
            body=body,
            attachments=attachments,
        )
        audit(conn, person.employee_id if person else "unknown sender", "ticket_created", ticket_id=ticket_id)
        if person is None:
            reason = "The sender isn't in the directory"
            self.store.update(
                conn,
                ticket_id,
                status="with_technician",
                category="general",
                priority="P3",
                queue="Service Desk",
                decision="escalate",
                decision_reason=reason,
                risk="medium",
                risk_reasons=[reason],
            )
        else:
            enqueue(conn, "run_agent", {"ticket_id": ticket_id}, key=f"run:{ticket_id}:0")
        return ticket_id

    def employee_reply(
        self, ticket_id: int, person: Person, body: str, attachments: list[NewAttachment] | None = None
    ) -> None:
        with self.pool.connection() as conn, conn.transaction():
            self._reply(conn, ticket_id, person, body, attachments or [])

    def _reply(
        self, conn: Conn, ticket_id: int, person: Person, body: str, attachments: list[NewAttachment]
    ) -> None:
        row = one(conn, "SELECT * FROM tickets WHERE id = %s FOR UPDATE", (ticket_id,))
        ticket = Ticket(**row)
        if ticket.requester_id != person.employee_id:
            raise TicketError("There is no such ticket.")
        message_id = self.store.add_message(conn, ticket_id, "employee", body, author_id=person.employee_id)
        for a in attachments:
            self.store.attach(conn, ticket_id, a)
        if ticket.status in ("new", "working", "waiting_employee"):
            self.store.update(conn, ticket_id, status="working")
            payload = {"ticket_id": ticket_id, "message_id": message_id}
            enqueue(conn, "run_agent", payload, key=f"run:{ticket_id}:{message_id}")
        elif ticket.status == "waiting_identity" and not is_thanks(body):
            # Whoever writes back instead of typing the code needs a person, for example without their phone.
            self.actions.cancel_open(conn, ticket_id, "the employee wrote back instead of entering the code")
            payload = {"ticket_id": ticket_id}
            enqueue(conn, "resume_agent", payload, key=f"resume:reply:{message_id}")
        elif ticket.status in ("resolved", "closed"):
            if is_thanks(body):
                self.confirm(conn, ticket)
            else:
                self.reopen(conn, ticket)

    def confirm(self, conn: Conn, ticket: Ticket) -> None:
        audit(conn, ticket.requester_id or "unknown", "resolution_confirmed", ticket_id=ticket.id)
        record_outcome(conn, token(ticket.id), used_articles(conn, ticket), helped=True)
        self.store.update(conn, ticket.id, status="closed", close_reason="confirmed", closed_at=_now(conn))

    def reopen(self, conn: Conn, ticket: Ticket) -> None:
        """It didn't help. A person takes over, as the reply promised."""
        audit(conn, ticket.requester_id or "unknown", "ticket_reopened", ticket_id=ticket.id)
        record_outcome(conn, token(ticket.id), used_articles(conn, ticket), helped=False)
        self.store.update(
            conn,
            ticket.id,
            status="with_technician",
            resolved_at=None,
            closed_at=None,
            close_reason=None,
            first_response_at=None,
            decision_reason="The answer didn't solve it",
        )

    def verify(self, ticket_id: int, person: Person, code: str) -> VerifyResult:
        action = self._own_action(ticket_id, person)
        result = self.actions.verify_code(action.id, person.employee_id, code)
        if result in ("ok", "cancelled"):
            self._resume(ticket_id, f"identity:{action.id}")
        return result

    def new_code(self, ticket_id: int, person: Person) -> SendResult:
        return self.actions.send_code(self._own_action(ticket_id, person).id)

    def _own_action(self, ticket_id: int, person: Person) -> Action:
        action = self.actions.open_for_ticket(ticket_id)
        if action is None or action.employee_id != person.employee_id:
            raise TicketError("This ticket isn't waiting for a code.")
        return action

    # ---- technicians ----

    def decide(self, action_id: int, technician: Person, approve: bool, comment: str) -> Action:
        action = self.actions.decide(action_id, technician, approve, comment)
        self._resume(action.ticket_id, f"approval:{action.id}")
        return action

    def technician_reply(self, ticket_id: int, technician: Person, body: str) -> None:
        with self.pool.connection() as conn, conn.transaction():
            ticket = Ticket(**one(conn, "SELECT * FROM tickets WHERE id = %s FOR UPDATE", (ticket_id,)))
            text = f"{body.strip()}\n\n{technician.first_name}, Quillhaven IT"
            message_id = self.store.add_message(
                conn, ticket_id, "technician", text, author_id=technician.employee_id
            )
            self.answered(conn, ticket, message_id)
            if ticket.assigned_to is None:
                self.store.update(conn, ticket_id, assigned_to=technician.employee_id)

    def resolve(
        self, ticket_id: int, technician: Person, resolution: str, article_id: str | None = None
    ) -> None:
        """Close the work on a ticket. The resolution is what later articles are drafted from."""
        if not resolution.strip():
            raise TicketError("Write down what solved it.")
        with self.pool.connection() as conn, conn.transaction():
            ticket = Ticket(**one(conn, "SELECT * FROM tickets WHERE id = %s FOR UPDATE", (ticket_id,)))
            if ticket.status != "with_technician":
                raise TicketError("Only a ticket that is with a technician can be resolved by hand.")
            if (
                article_id
                and not conn.execute("SELECT 1 FROM kb_articles WHERE id = %s", (article_id,)).fetchone()
            ):
                raise TicketError(f"There is no article {article_id}.")
            conn.execute(
                "UPDATE tickets SET status = 'resolved', resolved_at = now(), updated_at = now(), resolution = %s, "
                "resolved_by = %s, linked_article = %s, "
                "first_response_at = coalesce(first_response_at, now()) WHERE id = %s",
                (resolution.strip(), technician.employee_id, article_id, ticket_id),
            )
            audit(conn, technician.employee_id, "ticket_resolved", ticket_id=ticket_id, article=article_id)
            if article_id is None:
                enqueue(conn, "draft_article", {"ticket_id": ticket_id}, key=f"draft:{ticket_id}")

    def note(self, ticket_id: int, technician: Person, body: str) -> None:
        with self.pool.connection() as conn, conn.transaction():
            self.store.add_message(
                conn, ticket_id, "technician", body.strip(), author_id=technician.employee_id, internal=True
            )

    def assign(self, ticket_id: int, technician: Person) -> None:
        with self.pool.connection() as conn, conn.transaction():
            self.store.update(conn, ticket_id, assigned_to=technician.employee_id)
            audit(conn, technician.employee_id, "ticket_assigned", ticket_id=ticket_id)

    # ---- both ----

    @staticmethod
    def answered(conn: Conn, ticket: Ticket, message_id: int) -> None:
        """A real answer went out: stop the first-response clock, and mail it to people who wrote by email."""
        conn.execute(
            "UPDATE tickets SET first_response_at = coalesce(first_response_at, now()) WHERE id = %s",
            (ticket.id,),
        )
        TicketService.mail_out(conn, ticket, message_id)

    @staticmethod
    def mail_out(conn: Conn, ticket: Ticket, message_id: int) -> None:
        if ticket.channel == "email":
            payload = {"ticket_id": ticket.id, "message_id": message_id}
            enqueue(conn, "send_email", payload, key=f"mail:{message_id}")

    def _resume(self, ticket_id: int, key: str) -> None:
        with self.pool.connection() as conn:
            enqueue(conn, "resume_agent", {"ticket_id": ticket_id}, key=f"resume:{key}")

    # ---- mailbox ----

    def receive(self, mail: Incoming, helpdesk: str) -> str:
        """Handle one email. Returns what was done with it. The same message is only ever handled once."""
        if helpdesk not in mail.recipients:
            return "not for us"
        if not mail.message_id:
            return "ignored: no Message-ID"
        with self.pool.connection() as conn, conn.transaction():
            fresh = conn.execute(
                "INSERT INTO email_messages (message_id, direction, address, subject, outcome) "
                "VALUES (%s, 'in', %s, %s, 'received') ON CONFLICT DO NOTHING",
                (mail.message_id, mail.sender, mail.subject),
            ).rowcount
            if not fresh:
                return "already handled"
            ticket_id, outcome = self._receive(conn, mail)
            conn.execute(
                "UPDATE email_messages SET ticket_id = %s, outcome = %s WHERE message_id = %s",
                (ticket_id, outcome, mail.message_id),
            )
        return outcome

    def _receive(self, conn: Conn, mail: Incoming) -> tuple[int | None, str]:
        if mail.automatic:
            return None, "ignored: automatic message"
        person = self.directory.by_email(mail.sender)
        number = find_token(mail.subject)
        stranger = ""
        if number is not None:
            row = conn.execute("SELECT * FROM tickets WHERE id = %s", (number,)).fetchone()
            if row and person and row["contact_email"].lower() == mail.sender:
                self._reply(conn, number, person, mail.body, mail.attachments)
                return number, f"added to {token(number)}"
            stranger = f"The subject names {token(number)}, but the email came from a different address."
        ticket_id = self._submit(
            conn, person, mail.sender, mail.subject, mail.body, mail.attachments, "email"
        )
        if stranger:
            self.store.add_message(conn, ticket_id, "system", stranger, internal=True)
        return ticket_id, f"opened {token(ticket_id)}"


def used_articles(conn: Conn, ticket: Ticket) -> list[str]:
    """The articles behind the last answer: the one a technician linked, or those the agent cited."""
    if ticket.resolved_by:
        return [ticket.linked_article] if ticket.linked_article else []
    row = conn.execute(
        "SELECT result FROM agent_runs WHERE ticket_id = %s AND status = 'done' ORDER BY id DESC LIMIT 1",
        (ticket.id,),
    ).fetchone()
    sources = row["result"].get("sources", []) if row else []
    return sorted({s["ref"].split(" ")[0] for s in sources})


def _now(conn: Conn) -> Any:
    return one(conn, "SELECT now() AS t")["t"]
