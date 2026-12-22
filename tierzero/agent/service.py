"""Runs the graph for a ticket and writes the outcome to the database.

Each run has its own thread of checkpoints. A run that is waiting for a person holds no process and no memory:
it can be resumed days later, by another worker, after a restart.
"""

from __future__ import annotations

from typing import Any, Literal, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from tierzero.agent import compose
from tierzero.agent.graph import RECURSION_LIMIT, build_graph
from tierzero.agent.model import AgentModel, build_model
from tierzero.agent.nodes.common import Deps
from tierzero.agent.state import AgentState
from tierzero.db import Conn, one
from tierzero.mockdir.directory import Directory
from tierzero.runtime import Runtime
from tierzero.safety.actions import ActionService
from tierzero.safety.audit import audit
from tierzero.tickets.service import TicketService
from tierzero.tickets.store import Message, Ticket, TicketStore

STATUS_AFTER = {
    "resolve": "resolved",
    "clarify": "waiting_employee",
    "escalate": "with_technician",
    "refuse": "with_technician",
}
RunStatus = Literal["waiting", "done"]


class RunResult(BaseModel):
    ticket_id: int
    status: RunStatus
    waiting_for: Literal["identity", "approval"] | None = None
    decision: str = ""
    reason: str = ""
    reply: str = ""
    queue: str = ""
    classification: dict[str, Any] = {}
    handover: dict[str, Any] = {}
    sources: list[dict[str, str]] = []
    trace: list[dict[str, Any]] = []
    usage: dict[str, Any] = {}


class AgentService:
    def __init__(self, rt: Runtime, model: AgentModel | None = None, *, verify: bool = True) -> None:
        self.pool = rt.pool
        self.store = TicketStore(rt.pool)
        self.actions = ActionService(rt.pool)
        self.model = model or build_model(rt.settings, rt.retriever)
        self.deps = Deps(
            model=self.model,
            retriever=rt.retriever,
            directory=Directory(rt.pool),
            actions=self.actions,
            limits=rt.settings.limits,
            verify=verify,
        )
        self.graph = build_graph(self.deps, PostgresSaver(rt.pool))

    @staticmethod
    def _config(thread_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}

    def run(self, ticket_id: int) -> RunResult:
        """Handle a new ticket or a new reply. A run that a crash cut short carries on where it stopped."""
        ticket = self.store.get(ticket_id)
        if ticket is None or ticket.requester_id is None:
            raise LookupError(f"ticket {ticket_id} has no known requester")
        with self.pool.connection() as conn:
            last = conn.execute(
                "SELECT thread_id, status FROM agent_runs WHERE ticket_id = %s ORDER BY id DESC LIMIT 1",
                (ticket_id,),
            ).fetchone()
        if last and last["status"] == "running":
            config = self._config(last["thread_id"])
            if self.graph.get_state(config).values:
                return self._drive(ticket_id, last["thread_id"], None)
            thread_id = last["thread_id"]
        else:
            with self.pool.connection() as conn, conn.transaction():
                n = one(conn, "SELECT count(*) AS n FROM agent_runs WHERE ticket_id = %s", (ticket_id,))["n"]
                thread_id = f"TZ-{ticket_id}-{n + 1}"
                conn.execute(
                    "INSERT INTO agent_runs (ticket_id, thread_id, model, status) VALUES (%s, %s, %s, 'running')",
                    (ticket_id, thread_id, self.model.name),
                )
                self.store.update(conn, ticket_id, status="working")
        earlier = [m for m in self.store.messages(ticket_id, internal=False) if m.author != "system"]
        subject, body = ticket.subject, ticket.body
        start = AgentState(
            ticket_id=ticket_id,
            requester_id=ticket.requester_id,
            subject=subject,
            body=_with_replies(body, earlier),
            earlier=[{"author": m.author, "body": m.body} for m in earlier if m.author != "employee"],
            attachments=[a.model_dump() for a in self.store.attachments(ticket_id)],
        )
        return self._drive(ticket_id, thread_id, start)

    def state_of(self, ticket_id: int) -> AgentState:
        """The saved state of the ticket's latest run. The evaluation reads the evidence from it."""
        with self.pool.connection() as conn:
            run = one(
                conn,
                "SELECT thread_id FROM agent_runs WHERE ticket_id = %s ORDER BY id DESC LIMIT 1",
                (ticket_id,),
            )
        return cast(AgentState, self.graph.get_state(self._config(run["thread_id"])).values)

    def resume(self, ticket_id: int) -> RunResult | None:
        """Wake a paused run. It reads what happened from the database, so calling this too often is harmless."""
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT thread_id FROM agent_runs WHERE ticket_id = %s AND status IN ('waiting', 'running') "
                "ORDER BY id DESC LIMIT 1",
                (ticket_id,),
            ).fetchone()
        if row is None:
            return None
        return self._drive(ticket_id, row["thread_id"], Command(resume="look at the database"))

    def _drive(self, ticket_id: int, thread_id: str, start: AgentState | Command[Any] | None) -> RunResult:
        config = self._config(thread_id)
        out = self.graph.invoke(cast(Any, start), config, durability="sync", version="v2")
        state = cast(AgentState, out.value)
        waiting_for = out.interrupts[0].value["waiting_for"] if out.interrupts else None
        result = RunResult(
            ticket_id=ticket_id,
            status="waiting" if waiting_for else "done",
            waiting_for=waiting_for,
            decision=state.get("decision", ""),
            reason=state.get("reason", ""),
            reply=state.get("reply", ""),
            queue=state.get("queue", ""),
            classification=state.get("classification", {}),
            handover=state.get("handover", {}),
            sources=_sources(state),
            trace=state.get("trace", []),
            usage=dict(state.get("usage", {})),
        )
        with self.pool.connection() as conn, conn.transaction():
            self._record(conn, thread_id, state, result)
        return result

    def _record(self, conn: Conn, thread_id: str, state: AgentState, r: RunResult) -> None:
        run = one(conn, "SELECT * FROM agent_runs WHERE thread_id = %s FOR UPDATE", (thread_id,))
        if run["status"] == "done":
            return
        was_waiting_for = run["result"].get("waiting_for")
        conn.execute(
            "UPDATE agent_runs SET status = %s, result = %s, trace = %s, usage = %s, "
            "finished_at = CASE WHEN %s = 'done' THEN now() END WHERE thread_id = %s",
            (
                r.status,
                Jsonb(r.model_dump(exclude={"trace", "usage"})),
                Jsonb(r.trace),
                Jsonb(r.usage),
                r.status,
                thread_id,
            ),
        )
        screening = state.get("screening", {})
        fields: dict[str, Any] = {
            "category": r.classification.get("category", "general"),
            "priority": r.classification.get("priority", "P3"),
            "system": r.classification.get("system", "unknown"),
            "queue": r.queue,
            "risk": screening.get("risk", "low"),
            "risk_reasons": screening.get("reasons", []),
        }
        if r.waiting_for:
            self.store.update(conn, r.ticket_id, **fields, status=f"waiting_{r.waiting_for}")
            if r.waiting_for == "identity" and was_waiting_for != "identity":
                self.deliver(conn, r.ticket_id, compose.letter(state, compose.IDENTITY_REQUEST), answer=True)
            return
        fields |= {"decision": r.decision, "decision_reason": r.reason, "status": STATUS_AFTER[r.decision]}
        self.store.update(conn, r.ticket_id, **fields)
        if r.decision == "resolve":
            conn.execute("UPDATE tickets SET resolved_at = now() WHERE id = %s", (r.ticket_id,))
        self.deliver(conn, r.ticket_id, r.reply, answer=r.decision in ("resolve", "clarify"))
        note = state.get("note", "")
        if note:
            self.store.add_message(conn, r.ticket_id, "agent", note, internal=True)
        audit(
            conn,
            "agent",
            f"ticket_{r.decision}",
            ticket_id=r.ticket_id,
            reason=r.reason,
            model=self.model.name,
        )

    def deliver(self, conn: Conn, ticket_id: int, body: str, *, answer: bool) -> None:
        """Put a reply on the ticket, and queue an email if that's how the ticket came in.

        "I've passed this on" isn't an answer, so it doesn't stop the first-response clock.
        """
        message_id = self.store.add_message(conn, ticket_id, "agent", body)
        ticket = Ticket(**one(conn, "SELECT * FROM tickets WHERE id = %s", (ticket_id,)))
        if answer:
            TicketService.answered(conn, ticket, message_id)
        else:
            TicketService.mail_out(conn, ticket, message_id)

    def give_up(self, ticket_id: int, why: str) -> None:
        """The run keeps failing. The ticket goes to a person, so nobody waits for an answer that won't come."""
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "UPDATE agent_runs SET status = 'failed', finished_at = now() "
                "WHERE ticket_id = %s AND status = 'running'",
                (ticket_id,),
            )
            self.actions.cancel_open(conn, ticket_id, "the assistant couldn't finish")
            conn.execute(
                "UPDATE tickets SET status = 'with_technician', decision = 'escalate', decision_reason = %s, "
                "queue = coalesce(queue, 'Service Desk'), priority = coalesce(priority, 'P3'), "
                "category = coalesce(category, 'general'), updated_at = now() WHERE id = %s",
                (why, ticket_id),
            )
            audit(conn, "system", "agent_failed", ticket_id=ticket_id, reason=why)


def _with_replies(body: str, messages: list[Message]) -> str:
    """The employee's later answers belong to the ticket text: they are what the next search needs."""
    return "\n\n".join([body, *(m.body for m in messages if m.author == "employee")])


def _sources(state: AgentState) -> list[dict[str, str]]:
    entries = [t for t in state.get("trace", []) if t["node"] == "route"]
    return cast(list[dict[str, str]], entries[-1]["detail"].get("sources", [])) if entries else []
