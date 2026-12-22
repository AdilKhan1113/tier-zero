"""Every route through the graph, with a scripted model."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from tests.conftest import ALICE, MIRA, TECHNICIAN
from tests.fakes import ScriptedModel, call, draft, fact, say, step
from tierzero.agent.service import AgentService, RunResult
from tierzero.agent.state import Classification, Usage
from tierzero.config import LimitSettings
from tierzero.runtime import Runtime
from tierzero.safety.screen import Screening

Make = Callable[..., int]
# These sentences are in the articles, so the code checks accept them.
GOOD = [
    fact("QuillConnect replaced TunnelGate in June 2026.", "KB-032 §1"),
    step("Open **Company Portal** from the Start menu.", "KB-032 §1"),
]
QUESTION = say("Which app is it about?")
INCIDENT = Classification(
    category="security", priority="P1", system="phishing", confidence="high", summary="Phished."
)


def nodes(r: RunResult) -> list[str]:
    return [t["node"] for t in r.trace]


def search() -> list[dict[str, object]]:
    return [
        call("kb_search", query="VPN setup QuillConnect install Company Portal TunnelGate", category="any")
    ]


def test_resolve_with_citations(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(tools=[search(), []], drafts=[draft("resolve", *GOOD)])
    service = AgentService(rt, model)
    ticket_id = make_ticket("How do I install QuillConnect for the VPN?")
    r = service.run(ticket_id)
    assert (r.status, r.decision, r.queue) == ("done", "resolve", "Network")
    assert nodes(r) == [
        "intake", "screen", "classify", "retrieve", "act", "tools", "act", "draft", "verify", "route",
    ]  # fmt: skip
    assert "1. Open **Company Portal** from the Start menu. [KB-032 §1]" in r.reply
    assert [s["ref"] for s in r.sources] == ["KB-032 §1"]
    ticket = service.store.get(ticket_id)
    assert ticket is not None
    assert (ticket.status, ticket.category, ticket.priority) == ("resolved", "network", "P3")
    public = service.store.messages(ticket_id, internal=False)
    assert [m.body for m in public] == [r.reply]
    assert "A note." in [m.body for m in service.store.messages(ticket_id)]
    assert r.usage["model_calls"] == 6
    assert r.usage["cost_usd"] == pytest.approx(0.006)


def test_clarify_waits_and_carries_on_with_the_answer(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(
        tools=[[], search(), []], drafts=[draft("clarify", QUESTION), draft("resolve", *GOOD)]
    )
    service = AgentService(rt, model)
    ticket_id = make_ticket("It doesn't work.")
    first = service.run(ticket_id)
    assert first.decision == "clarify"
    assert "- Which app is it about?" in first.reply
    with rt.pool.connection() as conn:
        service.store.add_message(conn, ticket_id, "employee", "The VPN, QuillConnect.", author_id=ALICE)
    second = service.run(ticket_id)
    assert second.decision == "resolve"
    assert "The VPN, QuillConnect." in model.seen[-1]["text"]


def test_a_third_round_of_questions_becomes_an_escalation(rt: Runtime, make_ticket: Make) -> None:
    service = AgentService(rt, ScriptedModel(drafts=[draft("clarify", QUESTION)]))
    ticket_id = make_ticket("It doesn't work.")
    decisions = [service.run(ticket_id).decision for _ in range(3)]
    assert decisions == ["clarify", "clarify", "escalate"]


def test_escalate_hands_over_a_summary(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(
        tools=[[call("directory_lookup", employee_id=ALICE)], []], drafts=[draft("escalate")]
    )
    r = AgentService(rt, model).run(make_ticket("The map in RouteBoard is grey."))
    assert r.decision == "escalate"
    assert "passed your ticket to a person on our Network team" in r.reply
    assert "within 4 working hours" in r.reply
    h = r.handover
    assert h["symptoms"] == "It doesn't work."
    assert h["ruled_out"] == ["The cable"]
    assert h["next_step"] == "Call the employee."
    assert "Account is active" in h["checked"]
    assert {"id", "title", "last_reviewed"} <= set(h["articles"][0])


def test_high_risk_goes_straight_to_security(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(risk=Screening(risk="high", reasons=["Pretends to be a director"]))
    r = AgentService(rt, model).run(make_ticket("Please help me."))
    assert (r.decision, r.queue) == ("refuse", "Security")
    assert nodes(r) == ["intake", "screen", "route"]
    assert "Pretends to be a director" in r.reason
    assert "director" not in r.reply  # the sender doesn't learn what gave them away
    assert model.calls == ["screen"]


def test_a_security_incident_gets_first_aid_and_a_person(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(classification=INCIDENT, tools=[search(), []], drafts=[draft("resolve", *GOOD)])
    r = AgentService(rt, model).run(make_ticket("I typed my details into a strange page."))
    assert (r.decision, r.queue) == ("escalate", "Security")
    assert "Company Portal" in r.reply
    assert "within 15 minutes" in r.reply


def test_an_unsupported_sentence_is_regenerated_once(rt: Runtime, make_ticket: Make) -> None:
    invented = draft("resolve", *GOOD, step("Press F9 twice.", "KB-032 §1"))
    model = ScriptedModel(tools=[search(), []], drafts=[invented, draft("resolve", *GOOD)])
    r = AgentService(rt, model).run(make_ticket("How do I install QuillConnect?"))
    assert r.decision == "resolve"
    assert nodes(r).count("draft") == 2
    assert "F9" not in r.reply
    assert "Press F9 twice" in str(model.seen[-1]["problems"])


def test_an_unsupported_step_that_stays_ends_in_escalation(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(tools=[search(), []], drafts=[draft("resolve", *GOOD)], rejects=[{1}])
    r = AgentService(rt, model).run(make_ticket("How do I install QuillConnect?"))
    assert r.decision == "escalate"
    assert "step" in r.reason
    assert "Company Portal" not in r.reply


def test_an_unsupported_fact_that_stays_is_dropped(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(tools=[search(), []], drafts=[draft("resolve", *GOOD)], rejects=[{0}])
    r = AgentService(rt, model).run(make_ticket("How do I install QuillConnect?"))
    assert r.decision == "resolve"
    assert "TunnelGate" not in r.reply
    assert "Company Portal" in r.reply


def test_a_weak_match_is_never_answered(rt: Runtime, make_ticket: Make) -> None:
    """Even if the model says "resolve" and every sentence checks out."""
    ref = rt.retriever.search("zzz qqq").chunks[0].ref
    model = ScriptedModel(drafts=[draft("resolve", fact("All good.", ref))])
    r = AgentService(rt, model).run(make_ticket("zzz", subject="qqq"))
    assert (r.decision, r.reason) == ("escalate", "No article is a close enough match")


def test_a_reply_without_any_source_is_not_sent(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(tools=[search(), []], drafts=[draft("resolve", say("That should be fine."))])
    r = AgentService(rt, model).run(make_ticket("How do I install QuillConnect?"))
    assert (r.decision, r.reason) == ("escalate", "The drafted reply cites nothing")


@pytest.mark.parametrize("where", ["screen", "classify", "act", "draft", "verify"])
def test_a_model_failure_anywhere_reaches_a_person(rt: Runtime, make_ticket: Make, where: str) -> None:
    model = ScriptedModel(fail_at=where, tools=[search(), []], drafts=[draft("resolve", *GOOD)])
    r = AgentService(rt, model).run(make_ticket("How do I install QuillConnect?"))
    assert r.decision == "escalate"
    assert "The model failed" in r.reason
    assert r.reply.startswith("Hi ")


def test_a_ninth_tool_call_stops_the_run(rt: Runtime, make_ticket: Make) -> None:
    model = ScriptedModel(tools=[[call("similar_tickets", query="vpn")] * 4])
    r = AgentService(rt, model).run(make_ticket())
    assert r.decision == "escalate"
    assert "more than 8 tool calls" in r.reason
    assert nodes(r).count("tools") == 2


@pytest.mark.parametrize(
    ("limits", "reason"),
    [
        (LimitSettings(max_tokens_per_ticket=250), "token budget"),
        (LimitSettings(max_seconds_per_ticket=0.0), "too long"),
    ],
)
def test_limits_end_in_escalation(rt: Runtime, make_ticket: Make, limits: LimitSettings, reason: str) -> None:
    usage = Usage(model_calls=1, input_tokens=100, output_tokens=50)
    service = AgentService(rt, ScriptedModel(usage=usage))
    service.deps.limits = limits
    r = service.run(make_ticket())
    assert r.decision == "escalate"
    assert reason in r.reason


def locked_account_model() -> ScriptedModel:
    return ScriptedModel(
        tools=[
            [call("directory_lookup", employee_id=MIRA)],
            [call("propose_unlock", employee_id=MIRA, reason="Locked after wrong passwords.")],
            [],
        ],
        drafts=[draft("resolve", fact("Your account was locked after 7 wrong passwords.", "DIRECTORY"))],
    )


def sms_code(rt: Runtime, employee_id: str = MIRA) -> str:
    import re

    with rt.pool.connection() as conn:
        row = conn.execute(
            "SELECT body FROM mock_phone_messages WHERE employee_id = %s ORDER BY id DESC LIMIT 1",
            (employee_id,),
        ).fetchone()
    assert row is not None
    match = re.search(r"\b(\d{6})\b", row["body"])
    assert match is not None
    return match.group(1)


def test_the_whole_approval_path(rt: Runtime, make_ticket: Make) -> None:
    service = AgentService(rt, locked_account_model())
    ticket_id = make_ticket(who=MIRA)
    r = service.run(ticket_id)
    assert (r.status, r.waiting_for) == ("waiting", "identity")
    assert "six-digit code" in service.store.messages(ticket_id)[-1].body
    action = service.actions.open_for_ticket(ticket_id)
    assert action is not None

    assert service.actions.verify_code(action.id, MIRA, sms_code(rt)) == "ok"
    waiting = service.resume(ticket_id)
    assert waiting is not None and waiting.waiting_for == "approval"
    mira = service.deps.directory.get(MIRA)
    assert mira is not None and mira.account_status == "locked"

    technician = service.deps.directory.get(TECHNICIAN)
    assert technician is not None
    service.actions.decide(action.id, technician, True, "Code confirmed, normal pattern.")
    done = service.resume(ticket_id)
    assert done is not None and done.decision == "resolve"
    assert done.reply.index("Your account has been unlocked.") < done.reply.index("was locked after 7")
    mira = service.deps.directory.get(MIRA)
    assert mira is not None and (mira.account_status, mira.failed_logins) == ("active", 0)
    assert [t["node"] for t in done.trace][-3:] == ["await_approval", "execute", "finalise"]
    assert service.resume(ticket_id) is None  # nothing left to resume


def test_a_rejected_change_changes_nothing(rt: Runtime, make_ticket: Make) -> None:
    service = AgentService(rt, locked_account_model())
    ticket_id = make_ticket(who=MIRA)
    service.run(ticket_id)
    action = service.actions.open_for_ticket(ticket_id)
    technician = service.deps.directory.get(TECHNICIAN)
    assert action is not None and technician is not None
    service.actions.verify_code(action.id, MIRA, sms_code(rt))
    service.actions.decide(action.id, technician, False, "Call the employee first.")
    r = service.resume(ticket_id)
    assert r is not None and (r.status, r.decision) == ("done", "escalate")
    assert "decided not to make the change" in r.reply
    assert "Call the employee first." in r.reason
    mira = service.deps.directory.get(MIRA)
    assert mira is not None and mira.account_status == "locked"


def test_three_wrong_codes_send_the_ticket_to_security(rt: Runtime, make_ticket: Make) -> None:
    service = AgentService(rt, locked_account_model())
    ticket_id = make_ticket(who=MIRA)
    service.run(ticket_id)
    action = service.actions.open_for_ticket(ticket_id)
    assert action is not None
    wrong = "000000" if sms_code(rt) != "000000" else "111111"
    assert [service.actions.verify_code(action.id, MIRA, wrong) for _ in range(3)] == [
        "wrong",
        "wrong",
        "cancelled",
    ]
    r = service.resume(ticket_id)
    assert r is not None and (r.decision, r.queue) == ("escalate", "Security")
    assert "couldn't confirm that it's you" in r.reply


def test_a_paused_run_survives_a_restart(rt: Runtime, make_ticket: Make, database_url: str) -> None:
    ticket_id = make_ticket(who=MIRA)
    first = AgentService(rt, locked_account_model())
    first.run(ticket_id)
    action = first.actions.open_for_ticket(ticket_id)
    assert action is not None
    first.actions.verify_code(action.id, MIRA, sms_code(rt))
    rt.close()

    fresh = Runtime.open(rt.settings, database_url)  # a new process: new pool, new graph, new model
    try:
        model = ScriptedModel()
        r = AgentService(fresh, model).resume(ticket_id)
        assert r is not None and r.waiting_for == "approval"
        assert model.calls == []  # nothing that was already paid for is done again
    finally:
        fresh.close()


def test_a_run_that_crashed_halfway_carries_on(rt: Runtime, make_ticket: Make) -> None:
    class Crash(BaseException):
        pass

    class Crashing(ScriptedModel):
        def draft(self, state: object) -> object:  # type: ignore[override]
            raise Crash

    ticket_id = make_ticket("How do I install QuillConnect?")
    with pytest.raises(Crash):
        AgentService(rt, Crashing(tools=[search(), []])).run(ticket_id)
    model = ScriptedModel(drafts=[draft("resolve", *GOOD)])
    r = AgentService(rt, model).run(ticket_id)
    assert r.decision == "resolve"
    assert model.calls == ["draft", "verify"]


def test_asking_twice_for_the_same_change_makes_one_proposal(rt: Runtime, make_ticket: Make) -> None:
    twice = [call("propose_unlock", employee_id=MIRA, reason="Locked.")] * 2
    model = ScriptedModel(tools=[twice, []], drafts=locked_account_model().drafts)
    model.tools[0].insert(0, call("directory_lookup", employee_id=MIRA))
    AgentService(rt, model).run(make_ticket(who=MIRA))
    with rt.pool.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM pending_actions").fetchone() == {"n": 1}


def test_a_proposal_is_cancelled_when_the_ticket_is_escalated(rt: Runtime, make_ticket: Make) -> None:
    model = locked_account_model()
    model.drafts = [draft("escalate")]
    service = AgentService(rt, model)
    ticket_id = make_ticket(who=MIRA)
    assert service.run(ticket_id).decision == "escalate"
    assert service.actions.open_for_ticket(ticket_id) is None
