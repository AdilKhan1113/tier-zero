"""The life of an account change: proposed, identity checked, approved by a technician, carried out.

The agent can only call `propose`. Everything after that is started by a person.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Literal

from psycopg import errors
from pydantic import BaseModel

from tierzero.db import Conn, Pool, one
from tierzero.mockdir.directory import Directory, Person
from tierzero.safety.audit import audit

ActionKind = Literal["unlock", "password_reset"]
CODE_LIFETIME = timedelta(minutes=10)
MAX_ATTEMPTS = 3
MAX_SENDS = 3


class ActionError(Exception):
    """The request breaks a rule. The message is safe to show to the person who made it."""


class Action(BaseModel):
    id: int
    ticket_id: int
    kind: ActionKind
    employee_id: str
    requested_by: str
    reason: str
    risk_flags: list[str]
    status: str
    verified_at: datetime | None
    decided_by: str | None
    decided_at: datetime | None
    comment: str | None
    executed_at: datetime | None
    created_at: datetime


VerifyResult = Literal["ok", "wrong", "cancelled", "expired"]
SendResult = Literal["sent", "still valid", "no more codes", "not waiting"]
WRONG_CODES = "three wrong codes"


class ActionService:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool
        self.directory = Directory(pool)

    def get(self, action_id: int) -> Action:
        with self.pool.connection() as conn:
            return Action(**one(conn, "SELECT * FROM pending_actions WHERE id = %s", (action_id,)))

    def open_for_ticket(self, ticket_id: int) -> Action | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT * FROM pending_actions WHERE ticket_id = %s "
                "AND status IN ('waiting_identity', 'waiting_approval', 'approved') ORDER BY id LIMIT 1",
                (ticket_id,),
            ).fetchone()
        return Action(**row) if row else None

    def propose(
        self, ticket_id: int, kind: ActionKind, employee_id: str, requested_by: str, reason: str
    ) -> Action:
        """Record a proposal. Calling it twice for the same ticket and kind returns the first one."""
        person = self.directory.get(employee_id)
        if employee_id != requested_by:
            raise ActionError("An account change can only be proposed for the person who raised the ticket.")
        if person is None or person.account_status == "disabled":
            raise ActionError("This account is disabled. Only a technician can deal with that.")
        if kind == "unlock" and person.account_status != "locked":
            raise ActionError("This account isn't locked, so there is nothing to unlock.")
        flags = risk_flags(person)
        with self.pool.connection() as conn, conn.transaction():
            row = conn.execute(
                "INSERT INTO pending_actions (ticket_id, kind, employee_id, requested_by, reason, risk_flags) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING *",
                (ticket_id, kind, employee_id, requested_by, reason, flags),
            ).fetchone()
            if row is None:
                row = one(
                    conn,
                    "SELECT * FROM pending_actions WHERE ticket_id = %s AND kind = %s "
                    "AND status IN ('waiting_identity', 'waiting_approval', 'approved')",
                    (ticket_id, kind),
                )
            else:
                audit(
                    conn,
                    "agent",
                    "action_proposed",
                    ticket_id=ticket_id,
                    action_id=row["id"],
                    kind=kind,
                    reason=reason,
                )
        return Action(**row)

    def send_code(self, action_id: int) -> SendResult:
        """Send a one-time code to the registered phone (here: a table that the demo shows as a phone).

        Calling it again does nothing while the last code is valid. An expired one is replaced, at most twice, and
        wrong attempts keep counting.
        """
        code = f"{secrets.randbelow(1_000_000):06d}"
        salt = secrets.token_hex(8)
        with self.pool.connection() as conn, conn.transaction():
            action = one(conn, "SELECT * FROM pending_actions WHERE id = %s FOR UPDATE", (action_id,))
            if action["status"] != "waiting_identity":
                return "not waiting"
            sent = conn.execute(
                "INSERT INTO verification_codes AS v (action_id, salt, code_hash, expires_at) "
                "VALUES (%s, %s, %s, now() + %s) ON CONFLICT (action_id) DO UPDATE SET salt = EXCLUDED.salt, "
                "code_hash = EXCLUDED.code_hash, expires_at = EXCLUDED.expires_at, sends = v.sends + 1 "
                "WHERE v.expires_at < now() AND v.sends < %s",
                (action_id, salt, _hash(salt, code), CODE_LIFETIME, MAX_SENDS),
            )
            if sent.rowcount:
                conn.execute(
                    "INSERT INTO mock_phone_messages (employee_id, body) VALUES (%s, %s)",
                    (
                        action["employee_id"],
                        f"Quillhaven IT: your one-time code for ticket TZ-{action['ticket_id']} is {code}. "
                        "It works once, for 10 minutes. We never ask you to tell it to anyone.",
                    ),
                )
                audit(conn, "system", "code_sent", ticket_id=action["ticket_id"], action_id=action_id)
                return "sent"
            valid = one(
                conn,
                "SELECT expires_at >= now() AS valid FROM verification_codes WHERE action_id = %s",
                (action_id,),
            )["valid"]
            return "still valid" if valid else "no more codes"

    def verify_code(self, action_id: int, employee_id: str, code: str) -> VerifyResult:
        """Check the code. Three wrong ones cancel the action. A late one can be replaced, see `send_code`."""
        with self.pool.connection() as conn, conn.transaction():
            action = one(conn, "SELECT * FROM pending_actions WHERE id = %s FOR UPDATE", (action_id,))
            if action["employee_id"] != employee_id:
                raise ActionError("This code belongs to someone else's request.")
            if action["status"] != "waiting_identity":
                raise ActionError("This request isn't waiting for a code.")
            entry = one(
                conn,
                "SELECT *, expires_at < now() AS late FROM verification_codes WHERE action_id = %s FOR UPDATE",
                (action_id,),
            )
            if entry["late"]:
                return "expired"
            if hmac.compare_digest(_hash(entry["salt"], code.strip()), entry["code_hash"]):
                conn.execute(
                    "UPDATE verification_codes SET used_at = now() WHERE action_id = %s", (action_id,)
                )
                conn.execute(
                    "UPDATE pending_actions SET status = 'waiting_approval', verified_at = now() WHERE id = %s",
                    (action_id,),
                )
                audit(
                    conn,
                    employee_id,
                    "identity_confirmed",
                    ticket_id=action["ticket_id"],
                    action_id=action_id,
                )
                return "ok"
            attempts = one(
                conn,
                "UPDATE verification_codes SET attempts = attempts + 1 WHERE action_id = %s RETURNING attempts",
                (action_id,),
            )["attempts"]
            audit(
                conn,
                employee_id,
                "wrong_code",
                ticket_id=action["ticket_id"],
                action_id=action_id,
                attempt=attempts,
            )
            if attempts >= MAX_ATTEMPTS:
                self._cancel(conn, action_id, action["ticket_id"], WRONG_CODES)
                return "cancelled"
            return "wrong"

    def decide(self, action_id: int, approver: Person, approve: bool, comment: str) -> Action:
        """A technician's decision. Recorded once, with who, when and why."""
        if not approver.is_staff:
            raise ActionError("Only a technician can approve or reject an account change.")
        if not comment.strip():
            raise ActionError("Give a reason for the decision. It goes into the audit log.")
        with self.pool.connection() as conn, conn.transaction():
            action = one(conn, "SELECT * FROM pending_actions WHERE id = %s FOR UPDATE", (action_id,))
            if action["status"] != "waiting_approval":
                raise ActionError("This request isn't waiting for approval.")
            if action["employee_id"] == approver.employee_id:
                raise ActionError("You can't approve a change to your own account.")
            row = one(
                conn,
                "UPDATE pending_actions SET status = %s, decided_by = %s, decided_at = clock_timestamp(), comment = %s "
                "WHERE id = %s RETURNING *",
                ("approved" if approve else "rejected", approver.employee_id, comment.strip(), action_id),
            )
            audit(
                conn,
                approver.employee_id,
                "action_approved" if approve else "action_rejected",
                ticket_id=action["ticket_id"],
                action_id=action_id,
                comment=comment.strip(),
            )
        return Action(**row)

    def execute(self, action_id: int) -> Action:
        """Carry out an approved action once. Whether it was approved is read from the database, not passed in."""
        action = self.get(action_id)
        if action.status == "executed":
            return action
        if action.status != "approved":
            raise ActionError(f"This action is {action.status}, so it can't be carried out.")
        with self.pool.connection() as conn:
            try:
                self.directory.execute(conn, action_id)
            except errors.InsufficientPrivilege as e:
                raise ActionError(str(e).splitlines()[0]) from e
        return self.get(action_id)

    def cancel(self, action_id: int, why: str) -> None:
        with self.pool.connection() as conn, conn.transaction():
            action = one(conn, "SELECT * FROM pending_actions WHERE id = %s FOR UPDATE", (action_id,))
            if action["status"] in ("waiting_identity", "waiting_approval", "approved"):
                self._cancel(conn, action_id, action["ticket_id"], why)

    def cancel_open(self, conn: Conn, ticket_id: int, why: str) -> None:
        """Cancel whatever is still open on a ticket, in the caller's transaction."""
        rows = conn.execute(
            "SELECT id FROM pending_actions WHERE ticket_id = %s "
            "AND status IN ('waiting_identity', 'waiting_approval') FOR UPDATE",
            (ticket_id,),
        ).fetchall()
        for row in rows:
            self._cancel(conn, row["id"], ticket_id, why)

    @staticmethod
    def _cancel(conn: Conn, action_id: int, ticket_id: int, why: str) -> None:
        conn.execute(
            "UPDATE pending_actions SET status = 'cancelled', comment = %s WHERE id = %s", (why, action_id)
        )
        audit(conn, "system", "action_cancelled", ticket_id=ticket_id, action_id=action_id, reason=why)


def _hash(salt: str, code: str) -> str:
    return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()


def risk_flags(person: Person) -> list[str]:
    """Things the approving technician should see before deciding."""
    flags = []
    if person.is_executive:
        flags.append("Executive account")
    if person.is_staff:
        flags.append("IT staff account")
    if person.failed_logins >= 10:
        flags.append(f"{person.failed_logins} failed sign-ins: could be someone guessing the password")
    if person.mfa_status != "registered":
        flags.append("No registered authenticator")
    return flags
