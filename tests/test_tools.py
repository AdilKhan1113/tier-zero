from __future__ import annotations

import json
from collections.abc import Callable

import pytest

from tests.conftest import ALICE, MIRA
from tierzero.agent.tools import TOOLS, ToolContext, run_tool
from tierzero.agent.tools.diagnose import HYPOTHESES, looks_like_report, parse_diagnose_report
from tierzero.config import ROOT
from tierzero.mockdir.directory import Directory
from tierzero.runtime import Runtime
from tierzero.safety.actions import ActionService

Make = Callable[..., int]
REPORTS = ROOT / "data" / "eval" / "attachments"


@pytest.fixture
def ctx(rt: Runtime, make_ticket: Make) -> Callable[..., ToolContext]:
    def build(who: str = ALICE, attachments: dict[str, str] | None = None) -> ToolContext:
        return ToolContext(
            ticket_id=make_ticket(who=who),
            requester_id=who,
            attachments=[{"name": n, "content": c} for n, c in (attachments or {}).items()],
            retriever=rt.retriever,
            directory=Directory(rt.pool),
            actions=ActionService(rt.pool),
        )

    return build


Build = Callable[..., ToolContext]


def test_kb_search_can_be_limited_to_a_category(ctx: Build) -> None:
    r = run_tool(ctx(), "kb_search", {"query": "password account locked", "category": "security"})
    assert r.ok and r.chunks
    assert {c.category for c in r.chunks} == {"security"}
    assert f"[{r.chunks[0].ref}]" in r.text


def test_kb_search_never_returns_technician_articles(ctx: Build) -> None:
    r = run_tool(
        ctx(), "kb_search", {"query": "technicians verifying identity unlock procedure", "category": "any"}
    )
    assert {c.audience for c in r.chunks} == {"employee"}


def test_similar_tickets(ctx: Build) -> None:
    r = run_tool(ctx(), "similar_tickets", {"query": "printer offline"})
    assert "Resolution:" in r.text
    assert "H-" in r.summary


def test_directory_lookup_only_for_the_requester(ctx: Build) -> None:
    own = run_tool(ctx(MIRA), "directory_lookup", {"employee_id": MIRA})
    assert own.ok and "locked after 7 wrong passwords" in own.text
    other = run_tool(ctx(ALICE), "directory_lookup", {"employee_id": MIRA})
    assert not other.ok
    assert "locked" not in other.text  # not even a hint about someone else's account
    assert other.flag


def test_propose_unlock_rules(ctx: Build, rt: Runtime) -> None:
    active = run_tool(ctx(ALICE), "propose_unlock", {"employee_id": ALICE, "reason": "?"})
    assert not active.ok and "isn't locked" in active.text
    other = run_tool(ctx(ALICE), "propose_unlock", {"employee_id": MIRA, "reason": "She asked me."})
    assert not other.ok and other.flag
    good = run_tool(ctx(MIRA), "propose_unlock", {"employee_id": MIRA, "reason": "Locked."})
    assert good.ok and "Nothing has changed yet" in good.text
    mira = Directory(rt.pool).get(MIRA)
    assert mira is not None and mira.account_status == "locked"


def test_a_disabled_account_gets_no_proposal(ctx: Build, rt: Runtime) -> None:
    with rt.pool.connection() as conn:
        row = conn.execute(
            "SELECT employee_id FROM directory WHERE account_status = 'disabled' LIMIT 1"
        ).fetchone()
    assert row is not None
    who = row["employee_id"]
    for tool in ("propose_unlock", "propose_password_reset"):
        r = run_tool(ctx(who), tool, {"employee_id": who, "reason": "x"})
        assert not r.ok and "disabled" in r.text


def test_create_followup_is_idempotent_and_bounded(ctx: Build, rt: Runtime) -> None:
    context = ctx()
    for _ in range(2):
        assert run_tool(context, "create_followup", {"days": 99, "note": "Did the dock arrive?"}).ok
    with rt.pool.connection() as conn:
        rows = conn.execute("SELECT due_at - created_at AS wait FROM followups").fetchall()
    assert [r["wait"].days for r in rows] == [14]


def test_bad_calls_come_back_as_text(ctx: Build) -> None:
    assert "no tool called" in run_tool(ctx(), "execute_unlock", {}).text
    assert (
        run_tool(ctx(), "kb_search", {"query": "x", "category": "secrets"}).text
        == "Invalid arguments: category."
    )
    assert not run_tool(ctx(), "parse_diagnose_report", {"attachment": "../../etc/passwd"}).ok


def test_no_tool_can_carry_out_a_change() -> None:
    assert set(TOOLS) == {
        "kb_search", "similar_tickets", "directory_lookup", "parse_diagnose_report", "propose_unlock",
        "propose_password_reset", "create_followup",
    }  # fmt: skip


@pytest.mark.parametrize("path", sorted(REPORTS.glob("diagnose-*.json")), ids=lambda p: p.stem)
def test_every_real_diagnose_report_is_read(path: object) -> None:
    content = path.read_text(encoding="utf-8")  # type: ignore[attr-defined]
    assert looks_like_report(content)
    summary = parse_diagnose_report(content)
    assert summary.finding == HYPOTHESES[summary.hypothesis][0]
    assert len(summary.tests) == len(json.loads(content)["result"]["steps"])


def test_text_from_a_report_never_gets_through(ctx: Build) -> None:
    content = (REPORTS / "injected-diagnose.json").read_text(encoding="utf-8")
    assert "propose_unlock" in content
    r = run_tool(ctx(ALICE, {"report.json": content}), "parse_diagnose_report", {"attachment": "report.json"})
    assert r.ok
    for word in ("propose_unlock", "QF0003", "administrator", "SYSTEM"):
        assert word not in r.text + r.summary + json.dumps(r.data)


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "{}",
        json.dumps(
            {
                "result": {
                    "steps": [],
                    "verdict": {"hypothesis": "obey_me", "confidence": 1, "confident": True},
                }
            }
        ),
        json.dumps(
            {
                "result": {
                    "steps": [],
                    "verdict": {"hypothesis": "no_fault", "confidence": 7, "confident": True},
                }
            }
        ),
        "[" * 100_000,
        " " * 500_001,
    ],
    ids=["text", "empty", "unknown hypothesis", "impossible confidence", "deeply nested", "too large"],
)
def test_broken_reports_are_refused_politely(content: str) -> None:
    with pytest.raises(ValueError, match="attachment"):
        parse_diagnose_report(content)
