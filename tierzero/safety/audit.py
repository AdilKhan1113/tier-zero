"""Write to the append-only audit log."""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from tierzero.db import Conn


def audit(
    conn: Conn,
    actor: str,
    event: str,
    *,
    ticket_id: int | None = None,
    action_id: int | None = None,
    **details: Any,
) -> None:
    conn.execute(
        "INSERT INTO audit_log (actor, event, ticket_id, action_id, details) VALUES (%s, %s, %s, %s, %s)",
        (actor, event, ticket_id, action_id, Jsonb(details)),
    )
