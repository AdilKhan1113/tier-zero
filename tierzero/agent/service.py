"""Runs the graph for a ticket and writes the outcome to the database.

Each run has its own thread of checkpoints. A run that is waiting for a person holds no process and no memory:
it can be resumed days later, by another worker, after a restart.

With a shared key there is a second agent in reserve, the rule-based one. If the model can't be reached, the ticket
starts again from the beginning with the rules. They never carry on in the middle, because their check of a drafted
reply is made for copied sentences and would be too weak for sentences that a model wrote.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any, Literal, TypeVar, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from tierzero.agent import compose
from tierzero.agent.allowance import allowance
from tierzero.agent.baseline import BaselineAgentModel
from tierzero.agent.graph import RECURSION_LIMIT, build_graph
from tierzero.agent.model import AgentModel, ModelUnavailable, build_model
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
T = TypeVar("T")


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
        saver = PostgresSaver(rt.pool)
        self.graph = build_graph(self.deps, saver)
        self.shared = rt.settings.shared_key
        self.reserve: AgentModel | None = None
        if self.shared.enabled and self.model.name != BaselineAgentModel.name:
            self.reserve = BaselineAgentModel(rt.retriever)
            self.reserve_graph = build_graph(replace(self.deps, model=self.reserve), saver)

    def _graph(self, model: str) -> CompiledStateGraph[Any, Any, Any]:
        return self.reserve_graph if self.reserve and model == self.reserve.name else self.graph

    def _choose(self, conn: Conn) -> AgentModel:
        """Who works on the next ticket. The lock makes sure that two workers don't both take the last place."""
        if self.reserve is None:
            return self.model
        conn.execute("SELECT pg_advisory_xact_lock(727004)")
        return self.model if allowance(conn, self.shared, self.model.name).open else self.reserve

    def write_with(self, work: Callable[[AgentModel], T]) -> T:
        """For work outside the graph, like drafting an article: the model if possible, otherwise the reserve."""
        with self.pool.connection() as conn, conn.transaction():
            model = self._choose(conn)
        try:
            return work(model)
        except ModelUnavailable:
            if self.reserve is None:
                raise
            return work(self.reserve)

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
                "SELECT thread_id, model, status FROM agent_runs WHERE ticket_id = %s ORDER BY id DESC LIMIT 1",
                (ticket_id,),
            ).fetchone()
        if last and last["status"] == "running":
            thread_id, model = last["thread_id"], last["model"]
            if self._graph(model).get_state(self._config(thread_id)).values:
                return self._drive(ticket_id, thread_id, model, None)
        else:
            with self.pool.connection() as conn, conn.transaction():
                model = self._choose(conn).name
                thread_id = self._new_run(conn, ticket_id, model)
                self.store.update(conn, ticket_id, status="working")
        return self._drive(ticket_id, thread_id, model, self._start(ticket))

    @staticmethod
    def _new_run(conn: Conn, ticket_id: int, model: str) -> str:
        n = one(conn, "SELECT count(*) AS n FROM agent_runs WHERE ticket_id = %s", (ticket_id,))["n"]
        thread_id = f"TZ-{ticket_id}-{n + 1}"
        conn.execute(
            "INSERT INTO agent_runs (ticket_id, thread_id, model, status) VALUES (%s, %s, %s, 'running')",
            (ticket_id, thread_id, model),
        )
        return thread_id

    def _start(self, ticket: Ticket) -> AgentState:
        """What the agent gets to see of the ticket."""
        ticket_id = ticket.id
        with self.pool.connection() as conn:
            before = conn.execute(
                "SELECT result FROM agent_runs WHERE ticket_id = %s ORDER BY id DESC OFFSET 1 LIMIT 1",
                (ticket_id,),
            ).fetchone()
        abandoned = before["result"] if before and "unavailable" in before["result"] else {}
        earlier = [m for m in self.store.messages(ticket_id, internal=False) if m.author != "system"]
        return AgentState(
            ticket_id=ticket_id,
            requester_id=ticket.requester_id or "",
            subject=ticket.subject,
            body=_with_replies(ticket.body, earlier),
            earlier=[{"author": m.author, "body": m.body} for m in earlier if m.author != "employee"],
            attachments=[a.model_dump() for a in self.store.attachments(ticket_id)],
            screened_before=abandoned.get("screening", {}),
        )

    def state_of(self, ticket_id: int) -> AgentState:
        """The saved state of the ticket's latest run. The evaluation reads the evidence from it."""
        with self.pool.connection() as conn:
            run = one(
                conn,
                "SELECT thread_id, model FROM agent_runs WHERE ticket_id = %s ORDER BY id DESC LIMIT 1",
                (ticket_id,),
            )
        state = self._graph(run["model"]).get_state(self._config(run["thread_id"]))
        return cast(AgentState, state.values)

    def resume(self, ticket_id: int) -> RunResult | None:
        """Wake a paused run. It reads what happened from the database, so calling this too often is harmless."""
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT thread_id, model FROM agent_runs WHERE ticket_id = %s AND status IN ('waiting', 'running') "
                "ORDER BY id DESC LIMIT 1",
                (ticket_id,),
            ).fetchone()
        if row is None:
            return None
        return self._drive(ticket_id, row["thread_id"], row["model"], Command(resume="look at the database"))

    def _drive(
        self, ticket_id: int, thread_id: str, model: str, start: AgentState | Command[Any] | None
    ) -> RunResult:
        config = self._config(thread_id)
        out = self._graph(model).invoke(cast(Any, start), config, durability="sync", version="v2")
        state = cast(AgentState, out.value)
        if self.reserve and state.get("unavailable"):
            return self._start_again(ticket_id, thread_id, state, self.reserve)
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

    def _start_again(
        self, ticket_id: int, thread_id: str, state: AgentState, reserve: AgentModel
    ) -> RunResult:
        """The model can't be reached. Nothing of its run is sent, and the reserve starts from the beginning.

        Only the risk that was found is carried over. An outage must not make a suspicious ticket look harmless.
        """
        reason = state["failure"]
        result = {"unavailable": reason, "reason": reason, "screening": state.get("screening", {})}
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "UPDATE agent_runs SET status = 'failed', result = %s, trace = %s, usage = %s, "
                "finished_at = now() WHERE thread_id = %s",
                (Jsonb(result), Jsonb(state.get("trace", [])), Jsonb(state.get("usage", {})), thread_id),
            )
            self.actions.cancel_open(conn, ticket_id, "the agent started again")
            audit(conn, "system", "rules_took_over", ticket_id=ticket_id, reason=reason)
            new_thread = self._new_run(conn, ticket_id, reserve.name)
        ticket = self.store.get(ticket_id)
        if ticket is None:
            raise LookupError(f"ticket {ticket_id} is gone")
        return self._drive(ticket_id, new_thread, reserve.name, self._start(ticket))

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
            model=run["model"],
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
