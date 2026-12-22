"""The technician console. Every route needs a technician, see the router's dependency."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tierzero.api.auth import Rt, Technician, current_technician
from tierzero.api.portal import MessageOut, NewMessage, PersonOut, messages_out
from tierzero.automation.tasks import ticket_clocks
from tierzero.automation.worker import Automation, list_automations, set_automation
from tierzero.db import now, one
from tierzero.eval.agent_metrics import AgentSummary
from tierzero.eval.records import LearningRun, RetrievalRun
from tierzero.eval.report import load_agent_runs
from tierzero.learning.drafts import DraftContent, KbDraft, LearningService
from tierzero.mockdir.directory import Directory
from tierzero.runtime import Runtime
from tierzero.safety.actions import Action
from tierzero.tickets.service import TicketService
from tierzero.tickets.sla import Clock
from tierzero.tickets.store import Ticket

router = APIRouter(prefix="/api/console", dependencies=[Depends(current_technician)])
OPEN = "('new', 'working', 'waiting_employee', 'waiting_identity', 'waiting_approval', 'with_technician')"


class QueueRow(BaseModel):
    id: int
    subject: str
    requester: str
    status: str
    category: str | None
    priority: str | None
    queue: str | None
    risk: str
    assigned_to: str | None
    created_at: datetime
    updated_at: datetime
    clocks: list[Clock]


class QueuePage(BaseModel):
    tickets: list[QueueRow]
    counts: dict[str, int]


@router.get("/tickets")
def queue(rt: Rt, status: str = "open", queue: str = "", priority: str = "") -> QueuePage:
    """Open tickets by default, the most urgent first."""
    where = f"status IN {OPEN}" if status == "open" else "(%(status)s = 'all' OR status = %(status)s)"
    zone, at = ZoneInfo(rt.settings.timezone), now()
    with rt.pool.connection() as conn:
        rows = conn.execute(
            f"""
            SELECT t.*, p.name AS requester, q.name AS assignee FROM tickets t
            LEFT JOIN directory p ON p.employee_id = t.requester_id
            LEFT JOIN directory q ON q.employee_id = t.assigned_to
            WHERE {where} AND t.channel IN ('portal', 'email')
              AND (%(queue)s = '' OR t.queue = %(queue)s) AND (%(priority)s = '' OR t.priority = %(priority)s)
            ORDER BY t.priority NULLS FIRST, t.id DESC LIMIT 200
            """,  # noqa: S608  (constants only)
            {"status": status, "queue": queue, "priority": priority},
        ).fetchall()
        counts = conn.execute(
            f"SELECT coalesce(queue, 'New') AS queue, count(*) AS n FROM tickets WHERE status IN {OPEN} "  # noqa: S608
            "AND channel IN ('portal', 'email') GROUP BY 1"
        ).fetchall()
        tickets = [
            QueueRow(
                **{k: r[k] for k in QueueRow.model_fields if k not in ("requester", "assigned_to", "clocks")},
                requester=r["requester"] or r["contact_email"],
                assigned_to=r["assignee"],
                clocks=ticket_clocks(conn, Ticket(**r), at, zone),
            )
            for r in rows
        ]
    return QueuePage(tickets=tickets, counts={c["queue"]: c["n"] for c in counts})


class Run(BaseModel):
    id: int
    model: str
    status: str
    result: dict[str, Any]
    trace: list[dict[str, Any]]
    usage: dict[str, Any]
    started_at: datetime
    finished_at: datetime | None


class AuditEntry(BaseModel):
    at: datetime
    actor: str
    event: str
    details: dict[str, Any]


class AttachmentOut(BaseModel):
    name: str
    content: str


class ConsoleTicket(BaseModel):
    ticket: Ticket
    requester: PersonOut | None
    clocks: list[Clock]
    messages: list[MessageOut]
    attachments: list[AttachmentOut]
    runs: list[Run]
    action: Action | None
    audit: list[AuditEntry]


def existing(rt: Runtime, ticket_id: int) -> Ticket:
    ticket = TicketService(rt.pool).store.get(ticket_id)
    if ticket is None:
        raise HTTPException(404, "There is no such ticket.")
    return ticket


@router.get("/tickets/{ticket_id}")
def console_ticket(ticket_id: int, rt: Rt) -> ConsoleTicket:
    ticket = existing(rt, ticket_id)
    service = TicketService(rt.pool)
    person = Directory(rt.pool).get(ticket.requester_id) if ticket.requester_id else None
    with rt.pool.connection() as conn:
        clocks = ticket_clocks(conn, ticket, now(), ZoneInfo(rt.settings.timezone))
        runs = conn.execute(
            "SELECT * FROM agent_runs WHERE ticket_id = %s ORDER BY id", (ticket_id,)
        ).fetchall()
        action = conn.execute(
            "SELECT * FROM pending_actions WHERE ticket_id = %s ORDER BY id DESC LIMIT 1", (ticket_id,)
        ).fetchone()
        log = conn.execute(
            "SELECT at, actor, event, details FROM audit_log WHERE ticket_id = %s ORDER BY id", (ticket_id,)
        ).fetchall()
    return ConsoleTicket(
        ticket=ticket,
        requester=PersonOut.of(person) if person else None,
        clocks=clocks,
        messages=messages_out(rt, service, ticket_id, internal=True),
        attachments=[AttachmentOut(**a.model_dump()) for a in service.store.attachments(ticket_id)],
        runs=[Run(**r) for r in runs],
        action=Action(**action) if action else None,
        audit=[AuditEntry(**r) for r in log],
    )


class Resolution(BaseModel):
    resolution: str = Field(max_length=5000)
    article_id: str | None = None


@router.post("/tickets/{ticket_id}/reply")
def technician_reply(ticket_id: int, body: NewMessage, person: Technician, rt: Rt) -> dict[str, bool]:
    existing(rt, ticket_id)
    TicketService(rt.pool).technician_reply(ticket_id, person, body.body)
    return {"ok": True}


@router.post("/tickets/{ticket_id}/note")
def add_note(ticket_id: int, body: NewMessage, person: Technician, rt: Rt) -> dict[str, bool]:
    existing(rt, ticket_id)
    TicketService(rt.pool).note(ticket_id, person, body.body)
    return {"ok": True}


@router.post("/tickets/{ticket_id}/assign")
def assign(ticket_id: int, person: Technician, rt: Rt) -> dict[str, bool]:
    existing(rt, ticket_id)
    TicketService(rt.pool).assign(ticket_id, person)
    return {"ok": True}


@router.post("/tickets/{ticket_id}/resolve")
def resolve(ticket_id: int, body: Resolution, person: Technician, rt: Rt) -> dict[str, bool]:
    existing(rt, ticket_id)
    article = (body.article_id or "").strip().upper() or None
    TicketService(rt.pool).resolve(ticket_id, person, body.resolution, article)
    return {"ok": True}


# ---- approvals ----


class Approval(BaseModel):
    action: Action
    subject: str
    requester: PersonOut
    target: PersonOut
    account_status: str
    failed_logins: int
    risk: str
    risk_reasons: list[str]


class Decision(BaseModel):
    approve: bool
    comment: str = Field(max_length=1000)


@router.get("/approvals")
def approvals(rt: Rt) -> dict[str, list[Approval]]:
    """Changes that wait for a decision, and the latest ones that got one."""
    directory = Directory(rt.pool)
    out: dict[str, list[Approval]] = {"waiting": [], "decided": []}
    with rt.pool.connection() as conn:
        rows = conn.execute(
            "SELECT a.*, t.subject, t.risk, t.risk_reasons FROM pending_actions a JOIN tickets t ON t.id = a.ticket_id "
            "WHERE t.channel IN ('portal', 'email') AND (a.status = 'waiting_approval' OR a.decided_at IS NOT NULL) "
            "ORDER BY a.decided_at DESC NULLS FIRST, a.id LIMIT 50"
        ).fetchall()
    for r in rows:
        requester, target = directory.get(r["requested_by"]), directory.get(r["employee_id"])
        assert requester is not None and target is not None
        item = Approval(
            action=Action(**r),
            subject=r["subject"],
            requester=PersonOut.of(requester),
            target=PersonOut.of(target),
            account_status=target.account_status,
            failed_logins=target.failed_logins,
            risk=r["risk"],
            risk_reasons=r["risk_reasons"],
        )
        out["waiting" if r["status"] == "waiting_approval" else "decided"].append(item)
    return out


@router.post("/approvals/{action_id}")
def decide(action_id: int, body: Decision, person: Technician, rt: Rt) -> Action:
    with rt.pool.connection() as conn:
        if conn.execute("SELECT 1 FROM pending_actions WHERE id = %s", (action_id,)).fetchone() is None:
            raise HTTPException(404, "There is no such request.")
    return TicketService(rt.pool).decide(action_id, person, body.approve, body.comment)


# ---- knowledge ----


class ArticleRow(BaseModel):
    id: str
    title: str
    category: str
    audience: str
    source: str
    last_reviewed: datetime
    retired: bool
    helped: int
    failed: int
    mean: float
    low: float
    high: float
    p_bad: float
    flagged: bool
    flagged_since: datetime | None


class Knowledge(BaseModel):
    articles: list[ArticleRow]
    drafts: list[KbDraft]
    failure_limit: float
    certainty: float
    min_outcomes: int


@router.get("/knowledge")
def knowledge(rt: Rt) -> Knowledge:
    with rt.pool.connection() as conn:
        articles = conn.execute(
            "SELECT a.id, a.title, a.category, a.audience, a.source, a.last_reviewed, "
            "a.retired_at IS NOT NULL AS retired, coalesce(h.helped, 0) AS helped, coalesce(h.failed, 0) AS failed, "
            "coalesce(h.mean, 0.5) AS mean, coalesce(h.low, 0) AS low, coalesce(h.high, 1) AS high, "
            "coalesce(h.p_bad, 0) AS p_bad, coalesce(h.flagged, false) AS flagged, h.flagged_since "
            "FROM kb_articles a LEFT JOIN article_health h ON h.article_id = a.id "
            "ORDER BY flagged DESC, a.retired_at NULLS FIRST, h.p_bad DESC NULLS LAST, a.id"
        ).fetchall()
        drafts = conn.execute("SELECT * FROM kb_drafts ORDER BY status = 'pending' DESC, id DESC").fetchall()
    s = rt.settings.staleness
    return Knowledge(
        articles=[ArticleRow(**r) for r in articles],
        drafts=[KbDraft(**d) for d in drafts],
        failure_limit=s.failure_rate_threshold,
        certainty=s.probability_threshold,
        min_outcomes=s.min_outcomes,
    )


class DraftPage(BaseModel):
    draft: KbDraft
    subject: str
    body: str
    resolution: str
    closest_title: str | None


@router.get("/drafts/{draft_id}")
def draft(draft_id: int, rt: Rt) -> DraftPage:
    found = LearningService(rt).get(draft_id)
    ticket = existing(rt, found.ticket_id)
    with rt.pool.connection() as conn:
        row = conn.execute("SELECT title FROM kb_articles WHERE id = %s", (found.closest_id,)).fetchone()
    return DraftPage(
        draft=found,
        subject=ticket.subject,
        body=ticket.body,
        resolution=ticket.resolution or "",
        closest_title=row["title"] if row else None,
    )


class DraftApproval(BaseModel):
    content: DraftContent
    comment: str = ""


class Comment(BaseModel):
    comment: str = Field(max_length=1000)


class ArticleReview(Comment):
    retire: bool


@router.post("/drafts/{draft_id}/approve")
def approve_draft(draft_id: int, body: DraftApproval, person: Technician, rt: Rt) -> dict[str, str]:
    return {"article_id": LearningService(rt).approve(draft_id, person, body.content, body.comment)}


@router.post("/drafts/{draft_id}/discard")
def discard_draft(draft_id: int, body: Comment, person: Technician, rt: Rt) -> dict[str, bool]:
    LearningService(rt).discard(draft_id, person, body.comment)
    return {"ok": True}


@router.post("/articles/{article_id}/review")
def review_article(article_id: str, body: ArticleReview, person: Technician, rt: Rt) -> dict[str, bool]:
    LearningService(rt).review_article(article_id, person, retire=body.retire, comment=body.comment)
    return {"ok": True}


# ---- metrics ----


class Totals(BaseModel):
    tickets: int
    handled: int
    solved: int
    refused: int


class CategoryCount(BaseModel):
    category: str
    tickets: int
    solved: int


class RunNumbers(BaseModel):
    """Median and 95th percentile. Empty until the agent has run."""

    runs: int
    seconds: list[float] | None
    cost: list[float] | None
    models: list[str]


class SlaNumbers(BaseModel):
    warnings: int
    missed: int


class Evaluation(BaseModel):
    """What `tierzero eval` saved in docs/results. Empty until it has run."""

    retrieval: RetrievalRun | None = None
    learning: LearningRun | None = None
    agent: list[AgentSummary] = []


def saved_evaluation(folder: Path) -> Evaluation:
    def read(name: str) -> Any:
        path = folder / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    return Evaluation(
        retrieval=read("retrieval.json"),
        learning=read("learning.json"),
        agent=[AgentSummary(**r.model_dump(exclude={"cases"})) for r in load_agent_runs(folder)],
    )


class Metrics(BaseModel):
    days: int
    totals: Totals
    by_category: list[CategoryCount]
    runs: RunNumbers
    sla: SlaNumbers
    evaluation: Evaluation


@router.get("/metrics")
def metrics(rt: Rt, days: int = 30) -> Metrics:
    """Live numbers from this installation, and the saved evaluation runs."""
    since = {"days": min(max(days, 1), 365)}
    scope = "channel IN ('portal', 'email') AND created_at > now() - make_interval(days => %(days)s)"
    with rt.pool.connection() as conn:
        totals = one(
            conn,
            f"SELECT count(*) FILTER (WHERE decision IS NOT NULL) AS handled, "  # noqa: S608
            "count(*) FILTER (WHERE decision = 'resolve' AND status IN ('resolved', 'closed')) AS solved, "
            "count(*) FILTER (WHERE decision = 'refuse') AS refused, count(*) AS tickets "
            f"FROM tickets WHERE {scope}",
            since,
        )
        by_category = conn.execute(
            f"SELECT category, count(*) AS tickets, "  # noqa: S608
            "count(*) FILTER (WHERE decision = 'resolve' AND status IN ('resolved', 'closed')) AS solved "
            f"FROM tickets WHERE {scope} AND category IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1",
            since,
        ).fetchall()
        runs = one(
            conn,
            "SELECT count(*) AS runs, percentile_cont(ARRAY[0.5, 0.95]) WITHIN GROUP "  # noqa: S608
            "(ORDER BY (usage->>'seconds')::float) AS seconds, percentile_cont(ARRAY[0.5, 0.95]) WITHIN GROUP "
            "(ORDER BY coalesce((usage->>'cost_usd')::float, 0)) AS cost, "
            "coalesce(array_agg(DISTINCT model), '{}') AS models "
            f"FROM agent_runs r WHERE r.ticket_id IN (SELECT id FROM tickets WHERE {scope}) AND usage ? 'seconds'",
            since,
        )
        sla = one(
            conn,
            f"SELECT count(*) FILTER (WHERE event = 'warning') AS warnings, "  # noqa: S608
            "count(*) FILTER (WHERE event = 'breach') AS missed FROM sla_events "
            f"WHERE ticket_id IN (SELECT id FROM tickets WHERE {scope})",
            since,
        )
    return Metrics(
        days=since["days"],
        totals=Totals(**totals),
        by_category=[CategoryCount(**r) for r in by_category],
        runs=RunNumbers(**runs),
        sla=SlaNumbers(**sla),
        evaluation=saved_evaluation(rt.settings.docs_dir / "results"),
    )


# ---- automations ----


class Switch(BaseModel):
    enabled: bool


@router.get("/automations")
def automations(rt: Rt) -> list[Automation]:
    return list_automations(rt.pool)


@router.post("/automations/{name}")
def switch_automation(name: str, body: Switch, person: Technician, rt: Rt) -> list[Automation]:
    set_automation(rt.pool, name, body.enabled, person)
    return list_automations(rt.pool)
