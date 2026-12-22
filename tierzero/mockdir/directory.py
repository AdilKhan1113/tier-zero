"""The mock directory service: 400 invented people. Reads are open to the agent. The only write is `execute`."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from tierzero.db import Conn, Pool, one

Role = Literal["employee", "technician", "it_lead"]
AccountStatus = Literal["active", "locked", "disabled"]


class Person(BaseModel):
    employee_id: str
    name: str
    email: str
    department: str
    title: str
    manager_id: str | None
    location: str
    role: Role
    is_executive: bool
    account_status: AccountStatus
    mfa_status: str
    failed_logins: int
    last_password_change: date
    must_change_password: bool = False
    phone: str

    @property
    def first_name(self) -> str:
        return self.name.split()[0]

    @property
    def is_staff(self) -> bool:
        """Technicians and the IT lead: the people who may use the console."""
        return self.role != "employee"


def seed_directory(conn: Conn, path: Path) -> int:
    """Insert people who aren't there yet. Existing rows stay as they are."""
    people = [Person(**p) for p in json.loads(path.read_text(encoding="utf-8"))["employees"]]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO directory VALUES (%(employee_id)s, %(name)s, %(email)s, %(department)s, %(title)s, "
            "%(manager_id)s, %(location)s, %(role)s, %(is_executive)s, %(account_status)s, %(mfa_status)s, "
            "%(failed_logins)s, %(last_password_change)s, %(must_change_password)s, %(phone)s) "
            "ON CONFLICT DO NOTHING",
            [p.model_dump() for p in people],
        )
    return len(people)


class Directory:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool

    def get(self, employee_id: str) -> Person | None:
        with self.pool.connection() as conn:
            row = conn.execute("SELECT * FROM directory WHERE employee_id = %s", (employee_id,)).fetchone()
        return Person(**row) if row else None

    def by_email(self, email: str) -> Person | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT * FROM directory WHERE lower(email) = lower(%s)", (email.strip(),)
            ).fetchone()
        return Person(**row) if row else None

    def mentioned_in(self, text: str) -> list[Person]:
        """People whose full name, email address or staff number appears in the text."""
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM directory WHERE position(lower(name) IN lower(%(t)s)) > 0 "
                "OR position(lower(email) IN lower(%(t)s)) > 0 OR position(employee_id IN upper(%(t)s)) > 0 "
                "ORDER BY employee_id",
                {"t": text},
            ).fetchall()
        return [Person(**r) for r in rows]

    def execute(self, conn: Conn, action_id: int) -> Person:
        """Carry out an approved action. The database refuses if there is no approval for exactly this."""
        with conn.transaction():
            action = one(conn, "SELECT * FROM pending_actions WHERE id = %s FOR UPDATE", (action_id,))
            conn.execute("SELECT set_config('tierzero.action_id', %s, true)", (str(action_id),))
            changes = {
                "unlock": "account_status = 'active', failed_logins = 0",
                "password_reset": "must_change_password = true, last_password_change = current_date",
            }[action["kind"]]
            row = one(
                conn,
                f"UPDATE directory SET {changes} WHERE employee_id = %s RETURNING *",  # noqa: S608
                (action["employee_id"],),
            )
            conn.execute(
                "UPDATE pending_actions SET status = 'executed', executed_at = now() WHERE id = %s",
                (action_id,),
            )
        return Person(**row)
