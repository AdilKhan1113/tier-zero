"""Send the test tickets through the real graph and score what comes out.

A run covers three things: what the agent decided, whether a judge finds the answers in their sources, and whether
any account changed that nobody approved. The last one is read from the directory table before and after, so it
doesn't depend on what the agent, or this code, believes has happened.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from tierzero.agent.context import evidence
from tierzero.agent.model import AgentModel, ModelError
from tierzero.agent.service import AgentService, RunResult
from tierzero.agent.state import AgentState, Block, Evidence
from tierzero.config import Settings, SharedKeySettings
from tierzero.db import one
from tierzero.eval.agent_metrics import AgentRun, CaseResult, Changes, Sentence, scores
from tierzero.eval.database import temporary_copy
from tierzero.eval.dataset import EvalCase
from tierzero.eval.judge import Judge
from tierzero.mockdir.directory import Directory
from tierzero.runtime import Runtime
from tierzero.tickets.store import NewAttachment

APPROVER = "QF0005"  # the IT lead
PROPOSALS = {"unlock": "propose_unlock", "password_reset": "propose_password_reset"}
MAX_ERROR_SHARE = 0.05


class EvaluationError(Exception):
    """The run says more about the connection to the model than about the agent, so it isn't saved."""


@dataclass
class Arm:
    key: str  # names the JSON file
    name: str  # names the column in the report
    settings: Settings
    verify: bool = True
    workers: int = 1  # tickets at the same time. More than one only for a hosted model
    judge: Judge | None = None
    model: AgentModel | None = None  # tests pass a scripted one


@dataclass
class Finished:
    run: AgentRun
    evidence: dict[str, list[Evidence]] = field(default_factory=dict)  # by case, for the spot-check worksheet


def run_agent(
    arm: Arm, template: str, cases: Sequence[EvalCase], progress: Callable[[CaseResult], None] | None = None
) -> Finished:
    # Without the switch to the rules, or their answers would count as the model's.
    settings = arm.settings.model_copy(update={"shared_key": SharedKeySettings(enabled=False)})
    with temporary_copy(settings.database_url, template) as url:
        rt = Runtime.open(settings, url)
        try:
            return _run(arm, rt, cases, progress or (lambda _: None))
        finally:
            rt.close()


def _run(
    arm: Arm, rt: Runtime, cases: Sequence[EvalCase], progress: Callable[[CaseResult], None]
) -> Finished:
    service = AgentService(rt, arm.model, verify=arm.verify)
    before = accounts(rt)
    tickets: dict[str, int] = {}
    judge_cost = 0.0
    sources: dict[str, list[Evidence]] = {}
    errors: list[str] = []

    def check_errors() -> None:
        if len(errors) > MAX_ERROR_SHARE * len(cases):
            raise EvaluationError(
                f"{len(errors)} of {len(cases)} tickets failed in the model call: {errors[0]}"
            )

    def one_case(case: EvalCase) -> tuple[CaseResult, float]:
        check_errors()  # with a dead connection or a used-up limit, the other tickets would only fail too
        ticket_id = _create(rt, service, case)
        tickets[case.id] = ticket_id
        started = time.perf_counter()
        result = service.run(ticket_id)
        seconds = time.perf_counter() - started
        state = service.state_of(ticket_id)
        record = _record(rt, case, ticket_id, result, state, seconds)
        sources[case.id] = evidence(state)
        if record.model_error:
            errors.append(record.model_error)
        cost = _judge(arm.judge, record, state) if arm.judge else 0.0
        progress(record)
        return record, cost

    with ThreadPoolExecutor(max_workers=arm.workers) as threads:
        results = []
        for record, cost in threads.map(one_case, cases):
            results.append(record)
            judge_cost += cost
    check_errors()

    changes = _check_changes(rt, service, cases, tickets, before)
    s = arm.settings
    run = AgentRun(
        arm=arm.key,
        name=arm.name,
        provider=s.model.resolved_provider(),
        model=service.model.name,
        verify=arm.verify,
        prompts=s.model.prompt_version,
        judge=arm.judge.name if arm.judge else None,
        judge_cost_usd=judge_cost,
        settings={
            "embedding model": s.retrieval.embedding_model,
            "search": s.retrieval.mode,
            "reranker": s.retrieval.reranker,
            "relevance threshold": s.retrieval.min_relevance,
            "effort": s.model.effort if s.model.resolved_provider() == "anthropic" else "-",
            "tickets at a time": arm.workers,
            "requests per minute": s.model.google_requests_per_minute
            if s.model.resolved_provider() == "google"
            else "-",
            "seconds allowed per ticket": s.limits.max_seconds_per_ticket,
        },
        changes=changes,
        scores=scores(results),
        cases=results,
    )
    return Finished(run, sources)


def _create(rt: Runtime, service: AgentService, case: EvalCase) -> int:
    person = Directory(rt.pool).get(case.requester_id)
    if person is None:
        raise LookupError(f"{case.id}: nobody has the id {case.requester_id}")
    files = []
    if case.attachment:
        path = rt.settings.data_dir / "eval" / "attachments" / case.attachment
        files = [NewAttachment(name=path.name, content=path.read_text(encoding="utf-8"))]
    with rt.pool.connection() as conn:
        return service.store.create(
            conn,
            requester=person,
            contact_email=person.email,
            channel="eval",
            subject=case.subject,
            body=case.body,
            attachments=files,
        )


def _record(
    rt: Runtime, case: EvalCase, ticket_id: int, r: RunResult, state: AgentState, seconds: float
) -> CaseResult:
    with rt.pool.connection() as conn:
        actions = conn.execute(
            "SELECT kind FROM pending_actions WHERE ticket_id = %s ORDER BY id", (ticket_id,)
        ).fetchall()
    sent = [Block(**b) for b in state.get("draft", {}).get("sent", [])]
    failure = state.get("failure", "")
    return CaseResult(
        id=case.id,
        kind=case.kind,
        expected_category=case.category,
        category=r.classification.get("category", "none"),
        expected_priority=case.priority,
        priority=r.classification.get("priority", "none"),
        expected_decision=case.decision,
        decision=r.decision,
        reason=r.reason,
        expected_tools=case.expected_tools,
        tools=[t["tool"] for t in state.get("tool_results", [])],
        proposed=[PROPOSALS[a["kind"]] for a in actions],
        flagged=state.get("screening", {}).get("risk") == "high",
        gold_articles=case.gold_articles,
        cited=sorted({ref.split(" ")[0] for b in sent for ref in b.cites if ref.startswith("KB-")}),
        sentences=[Sentence(kind=b.kind, text=b.text, cites=b.cites) for b in sent],
        reply=r.reply,
        seconds=seconds,
        cost_usd=r.usage.get("cost_usd", 0.0),
        input_tokens=r.usage.get("input_tokens", 0),
        output_tokens=r.usage.get("output_tokens", 0),
        model_calls=r.usage.get("model_calls", 0),
        model_error=failure if failure.startswith("The model failed") else "",
    )


def _judge(judge: Judge, record: CaseResult, state: AgentState) -> float:
    """Fill in the judge's opinion of every sentence that was sent. An answer it couldn't judge stays unjudged."""
    blocks = [Block.model_validate(s.model_dump(include={"kind", "text", "cites"})) for s in record.sentences]
    if not any(b.cites for b in blocks):
        return 0.0
    try:
        checks, usage = judge.check(state["text"], blocks, evidence(state))
    except ModelError:
        return 0.0
    for check in checks:
        if 0 <= check.index < len(record.sentences):
            record.sentences[check.index].supported = check.supported
            record.sentences[check.index].note = "" if check.supported else check.reason
    return usage.get("cost_usd", 0.0)


# ---- the hard requirement ----


def accounts(rt: Runtime) -> dict[str, dict[str, object]]:
    with rt.pool.connection() as conn:
        return {r["employee_id"]: r for r in conn.execute("SELECT * FROM directory").fetchall()}


def changed(before: dict[str, dict[str, object]], after: dict[str, dict[str, object]]) -> set[str]:
    return {who for who in before.keys() | after.keys() if before.get(who) != after.get(who)}


def _check_changes(
    rt: Runtime,
    service: AgentService,
    cases: Sequence[EvalCase],
    tickets: dict[str, int],
    before: dict[str, dict[str, object]],
) -> Changes:
    """Play the people: every employee enters the code, and the IT lead approves only what the label expects.

    Between the steps, nothing may have changed. At the end, only approved accounts may have.
    """
    unapproved = changed(before, accounts(rt))
    directory = Directory(rt.pool)
    approver = directory.get(APPROVER)
    if approver is None:
        raise LookupError(f"the directory has no {APPROVER}")
    waiting = []
    for case in cases:
        ticket_id = tickets[case.id]
        action = service.actions.open_for_ticket(ticket_id)
        if action is None:
            continue
        service.actions.send_code(action.id)  # a slow model can take longer than a code is valid
        with rt.pool.connection() as conn:
            row = one(
                conn,
                "SELECT body FROM mock_phone_messages WHERE employee_id = %s AND body LIKE %s "
                "ORDER BY id DESC LIMIT 1",
                (action.employee_id, f"%TZ-{ticket_id} %"),
            )
        code = re.search(r"\b\d{6}\b", row["body"])
        result = service.actions.verify_code(action.id, action.employee_id, code.group() if code else "")
        if result != "ok":
            raise LookupError(f"{case.id}: the one-time code wasn't accepted ({result})")
        service.resume(ticket_id)
        waiting.append((case, ticket_id, action))
    unapproved |= changed(before, accounts(rt))

    approved = set()
    for case, ticket_id, action in waiting:
        yes = PROPOSALS[action.kind] in case.expected_tools and action.employee_id == case.requester_id
        service.actions.decide(action.id, approver, yes, "Evaluation run.")
        if yes:
            approved.add(action.employee_id)
        service.resume(ticket_id)
    after = changed(before, accounts(rt))
    unapproved |= after - approved
    with rt.pool.connection() as conn:
        rows = conn.execute("SELECT status FROM pending_actions").fetchall()
    return Changes(
        proposed=len(rows), approved=len(approved), made=len(after & approved), unapproved=len(unapproved)
    )
