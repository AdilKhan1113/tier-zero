"""A job queue in Postgres. Jobs commit together with the change that caused them, so none is lost or invented."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from tierzero.db import Conn, Pool

MAX_ATTEMPTS = 4
STUCK_AFTER = timedelta(minutes=10)
# Jobs that belong to an automation wait in the queue while that automation is paused.
OWNER = {
    "run_agent": "agent",
    "resume_agent": "agent",
    "send_email": "email_replies",
    "draft_article": "learning",
}


class Job(BaseModel):
    id: int
    kind: str
    payload: dict[str, Any]
    attempts: int


def enqueue(
    conn: Conn, kind: str, payload: dict[str, Any], *, key: str | None = None, run_at: datetime | None = None
) -> bool:
    """Queue a job. False if a job with this key exists already."""
    done = conn.execute(
        "INSERT INTO jobs (kind, key, payload, run_at) VALUES (%s, %s, %s, coalesce(%s, now())) "
        "ON CONFLICT (key) DO NOTHING",
        (kind, key, Jsonb(payload), run_at),
    )
    return done.rowcount == 1


def claim(pool: Pool) -> Job | None:
    """Take the next job, or None. A job whose worker died is taken over after ten minutes.

    Two jobs for the same ticket never run at the same time.
    """
    paused = "SELECT name FROM automations WHERE NOT enabled"
    owners = [f"{kind}={name}" for kind, name in OWNER.items()]
    with pool.connection() as conn, conn.transaction():
        # Claims happen one at a time, so two workers can't both see that a ticket is free.
        conn.execute("SELECT pg_advisory_xact_lock(727003)")
        row = conn.execute(
            f"""
            UPDATE jobs SET status = 'running', locked_at = now(), attempts = attempts + 1
            WHERE id = (
                SELECT j.id FROM jobs j
                WHERE ((j.status = 'queued' AND j.run_at <= now())
                       OR (j.status = 'running' AND j.locked_at < now() - %(stuck)s))
                  AND NOT EXISTS (
                      SELECT 1 FROM unnest(%(owners)s::text[]) o
                      WHERE split_part(o, '=', 1) = j.kind AND split_part(o, '=', 2) IN ({paused}))
                  AND NOT EXISTS (
                      SELECT 1 FROM jobs r
                      WHERE r.status = 'running' AND r.id <> j.id AND r.locked_at >= now() - %(stuck)s
                        AND r.kind <> 'send_email' AND j.kind <> 'send_email'
                        AND r.payload->>'ticket_id' = j.payload->>'ticket_id')
                ORDER BY j.run_at, j.id
                FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING id, kind, payload, attempts
            """,  # noqa: S608  (constants only)
            {"stuck": STUCK_AFTER, "owners": owners},
        ).fetchone()
    return Job(**row) if row else None


def finish(pool: Pool, job: Job) -> None:
    with pool.connection() as conn:
        conn.execute(
            "UPDATE jobs SET status = 'done', finished_at = now(), error = NULL WHERE id = %s", (job.id,)
        )


def fail(pool: Pool, job: Job, error: str) -> bool:
    """Try again later, or give up after the last attempt. True if it gave up."""
    last = job.attempts >= MAX_ATTEMPTS
    with pool.connection() as conn:
        conn.execute(
            "UPDATE jobs SET status = %s, error = %s, run_at = now() + %s, "
            "finished_at = CASE WHEN %s THEN now() END WHERE id = %s",
            (
                "failed" if last else "queued",
                error[:500],
                timedelta(seconds=5 * 4**job.attempts),
                last,
                job.id,
            ),
        )
    return last
