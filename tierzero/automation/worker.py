"""The background process: runs the timed automations that are due, then the queued jobs."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from tierzero.agent.service import AgentService
from tierzero.automation import tasks
from tierzero.automation.queue import Job, claim, fail, finish
from tierzero.db import Pool, now, one
from tierzero.learning.drafts import LearningService
from tierzero.learning.staleness import refresh_health
from tierzero.mockdir.directory import Person
from tierzero.runtime import Runtime
from tierzero.safety.audit import audit
from tierzero.tickets import mail

log = logging.getLogger("tierzero.worker")
CITATION = re.compile(r"\[(KB-\d+) §(\d+)\]")
CAN_RUN = ("new", "working", "waiting_employee", "resolved")


class Automation(BaseModel):
    name: str
    description: str
    enabled: bool
    last_run_at: datetime | None
    last_result: str | None


def list_automations(pool: Pool) -> list[Automation]:
    with pool.connection() as conn:
        rows = conn.execute("SELECT * FROM automations ORDER BY name").fetchall()
    return [Automation(**r) for r in rows]


def set_automation(pool: Pool, name: str, enabled: bool, who: Person) -> None:
    """Pause or resume. Work for a paused automation stays queued and isn't lost."""
    with pool.connection() as conn, conn.transaction():
        changed = conn.execute(
            "UPDATE automations SET enabled = %s, next_run_at = now() WHERE name = %s AND enabled <> %s",
            (enabled, name, enabled),
        ).rowcount
        if changed:
            event = "automation_resumed" if enabled else "automation_paused"
            audit(conn, who.employee_id, event, automation=name)


class Worker:
    def __init__(self, rt: Runtime, agent: AgentService | None = None) -> None:
        self.settings = rt.settings
        self.pool = rt.pool
        self.agent = agent or AgentService(rt)
        self.learning = LearningService(rt)
        self.tasks: dict[str, Callable[[datetime], str]] = {
            "email_intake": lambda t: tasks.email_intake(self.pool, self.settings, t),
            "sla_timers": lambda t: tasks.sla_timers(self.pool, self.settings, t),
            "followups": lambda t: tasks.followups(self.pool, self.settings, t),
            "daily_digest": lambda t: tasks.daily_digest(self.pool, self.settings, t),
            "staleness": lambda _: self._staleness(),
        }
        self.jobs: dict[str, Callable[[dict[str, Any]], None]] = {
            "run_agent": self._run_agent,
            "resume_agent": self._resume_agent,
            "send_email": self._send_email,
            "send_notice": self._send_notice,
            "draft_article": self._draft_article,
        }

    # ---- timed automations ----

    def tick(self, at: datetime | None = None) -> dict[str, str]:
        """Run every automation that is due. Several workers can do this: each run is claimed by one of them."""
        with self.pool.connection() as conn:
            due = conn.execute(
                "UPDATE automations SET next_run_at = now() + every "
                "WHERE enabled AND every IS NOT NULL AND next_run_at <= now() RETURNING name"
            ).fetchall()
        results = {}
        for name in sorted(r["name"] for r in due):
            try:
                result = self.tasks[name](at or now())
            except Exception as e:
                log.warning("%s failed: %s", name, type(e).__name__)
                result = f"Failed: {type(e).__name__}"
            results[name] = result
            with self.pool.connection() as conn:
                conn.execute(
                    "UPDATE automations SET last_run_at = now(), last_result = %s WHERE name = %s",
                    (result, name),
                )
        return results

    # ---- jobs ----

    def work(self) -> bool:
        """Do one job. False if there was nothing to do."""
        job = claim(self.pool)
        if job is None:
            return False
        try:
            self.jobs[job.kind](job.payload)
        except Exception as e:
            log.exception("job %s (%s) failed", job.id, job.kind)
            if fail(self.pool, job, f"{type(e).__name__}: {e}"):
                self._gave_up(job)
        else:
            finish(self.pool, job)
        return True

    def drain(self, limit: int = 200) -> int:
        """Work until the queue is empty. For tests and the command line."""
        done = 0
        while done < limit and self.work():
            done += 1
        return done

    def _gave_up(self, job: Job) -> None:
        if job.kind in ("run_agent", "resume_agent"):
            self.agent.give_up(job.payload["ticket_id"], "The assistant had a technical problem")

    def _run_agent(self, payload: dict[str, Any]) -> None:
        ticket_id = payload["ticket_id"]
        with self.pool.connection() as conn:
            status = one(conn, "SELECT status FROM tickets WHERE id = %s", (ticket_id,))["status"]
            covered = conn.execute(
                "SELECT 1 FROM agent_runs r JOIN ticket_messages m ON m.id = %s "
                "WHERE r.ticket_id = %s AND r.status <> 'running' AND r.started_at > m.created_at",
                (payload.get("message_id"), ticket_id),
            ).fetchone()
        if status in CAN_RUN and not covered:
            self.agent.run(ticket_id)

    def _staleness(self) -> str:
        self.learning.index_approved()
        new = refresh_health(self.pool, self.settings.staleness)
        return f"newly flagged: {', '.join(new)}" if new else "no new flags"

    def _draft_article(self, payload: dict[str, Any]) -> None:
        self.agent.write_with(lambda model: self.learning.write_draft(payload["ticket_id"], model))

    def _resume_agent(self, payload: dict[str, Any]) -> None:
        self.agent.resume(payload["ticket_id"])

    def _send_email(self, payload: dict[str, Any]) -> None:
        ticket = self.agent.store.get(payload["ticket_id"])
        if ticket is None:
            return
        with self.pool.connection() as conn:
            body = one(conn, "SELECT body FROM ticket_messages WHERE id = %s", (payload["message_id"],))[
                "body"
            ]
            reply_to = mail.last_incoming(conn, ticket.id)
            ids = [m[0] for m in CITATION.findall(body)]
            titles = conn.execute(
                "SELECT id, title FROM kb_articles WHERE id = ANY(%s) ORDER BY id", (ids,)
            ).fetchall()
        base = self.settings.portal_url
        sources = "\n".join(f"{r['id']} {r['title']}: {base}/kb/{r['id']}" for r in titles)
        text = "\n\n".join(
            [
                body.replace("**", "").replace("`", ""),
                *([f"Sources\n{sources}"] if sources else []),
                f"Your ticket: {base}/tickets/{ticket.id}",
            ]
        )
        message = mail.outgoing(self.settings.mail, ticket, payload["message_id"], text, reply_to)
        mail.send(self.pool, self.settings.mail, message, ticket.id)

    def _send_notice(self, payload: dict[str, Any]) -> None:
        message = mail.notice(
            self.settings.mail, payload["key"], payload["to"], payload["subject"], payload["body"]
        )
        mail.send(self.pool, self.settings.mail, message, None)

    # ---- the process ----

    def run_forever(self, stop: threading.Event, job_threads: int = 2, idle_seconds: float = 0.5) -> None:
        """Until `stop` is set. The timer has its own thread, so a slow answer never holds up the mailbox."""

        def loop(step: Callable[[], object]) -> None:
            while not stop.is_set():
                try:
                    busy = step()
                except Exception as e:  # for example the database restarting
                    log.warning("worker loop: %s", type(e).__name__)
                    busy = False
                if not busy:
                    stop.wait(idle_seconds)

        def timer() -> bool:
            self.tick()
            return False

        log.info("worker started, model: %s", self.agent.model.name)
        threads = [
            threading.Thread(target=loop, args=(step,)) for step in (timer, *[self.work] * job_threads)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        log.info("worker stopped")
