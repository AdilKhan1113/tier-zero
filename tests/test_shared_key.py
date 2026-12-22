"""One key for everybody: when the model is out of reach, the rules start the ticket again from the beginning."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from tests.conftest import MIRA, TECHNICIAN, Login
from tests.fakes import ScriptedModel, draft
from tests.test_graph import GOOD, locked_account_model, search, sms_code
from tierzero.agent.baseline import BaselineAgentModel
from tierzero.agent.model import ModelError, ModelUnavailable
from tierzero.agent.service import AgentService
from tierzero.config import ModelSettings, SharedKeySettings
from tierzero.eval.dataset import load_cases
from tierzero.eval.run_agent import Arm, EvaluationError, run_agent
from tierzero.runtime import Runtime
from tierzero.safety.screen import Screening

Make = Callable[..., int]
RULES = BaselineAgentModel.name
VPN = "How do I install QuillConnect for the VPN on my laptop, please?"


@pytest.fixture
def shared(rt: Runtime) -> Runtime:
    rt.settings = rt.settings.model_copy(update={"shared_key": SharedKeySettings(enabled=True)})
    return rt


def down(where: str = "screen", **more: Any) -> ScriptedModel:
    options = {"tools": [search(), []], "drafts": [draft("resolve", *GOOD)]} | more
    return ScriptedModel(fail_at=where, unavailable=True, **options)


def runs(rt: Runtime, ticket_id: int) -> list[tuple[str, str]]:
    with rt.pool.connection() as conn:
        rows = conn.execute(
            "SELECT model, status FROM agent_runs WHERE ticket_id = %s ORDER BY id", (ticket_id,)
        ).fetchall()
    return [(r["model"], r["status"]) for r in rows]


@pytest.mark.parametrize("where", ["screen", "classify", "act", "draft", "verify"])
def test_the_rules_take_over_from_the_beginning(shared: Runtime, make_ticket: Make, where: str) -> None:
    service = AgentService(shared, down(where))
    ticket_id = make_ticket(VPN)
    r = service.run(ticket_id)
    assert runs(shared, ticket_id) == [("scripted", "failed"), (RULES, "done")]
    assert [t["node"] for t in r.trace][:4] == ["intake", "screen", "classify", "retrieve"]
    assert "The model failed" not in r.reason
    # The employee gets one answer, and no word of it comes from the run that was abandoned.
    assert [m.body for m in service.store.messages(ticket_id, internal=False)] == [r.reply]
    assert "without an LLM" in service.store.messages(ticket_id)[-1].body
    with shared.pool.connection() as conn:
        log = conn.execute(
            "SELECT event, details FROM audit_log WHERE ticket_id = %s ORDER BY id", (ticket_id,)
        )
        events = {e["event"]: e["details"] for e in log}
    assert "the provider is down" in events["rules_took_over"]["reason"]
    assert events[f"ticket_{r.decision}"]["model"] == RULES


def test_without_the_mode_a_person_takes_over(rt: Runtime, make_ticket: Make) -> None:
    ticket_id = make_ticket(VPN)
    r = AgentService(rt, down()).run(ticket_id)
    assert (r.decision, runs(rt, ticket_id)) == ("escalate", [("scripted", "done")])


def test_an_answer_that_fails_because_of_the_ticket_still_goes_to_a_person(
    shared: Runtime, make_ticket: Make
) -> None:
    """For example a model that declines to answer. The weaker rules must not get a second try at that."""
    ticket_id = make_ticket(VPN)
    r = AgentService(shared, ScriptedModel(fail_at="screen")).run(ticket_id)
    assert (r.decision, runs(shared, ticket_id)) == ("escalate", [("scripted", "done")])


def test_a_risk_that_was_found_is_kept(shared: Runtime, make_ticket: Make) -> None:
    service = AgentService(shared, down("draft", risk=Screening(risk="medium", reasons=["Sounds rehearsed"])))
    ticket_id = make_ticket(VPN)
    service.run(ticket_id)
    ticket = service.store.get(ticket_id)
    assert ticket is not None and (ticket.risk, ticket.risk_reasons) == ("medium", ["Sounds rehearsed"])


def test_a_crash_right_after_the_switch_loses_nothing(
    shared: Runtime, make_ticket: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Crash(BaseException):
        pass

    def crash(*_: object) -> None:
        raise Crash

    ticket_id = make_ticket(VPN)
    model = down("draft", risk=Screening(risk="medium", reasons=["Sounds rehearsed"]))
    with monkeypatch.context() as m, pytest.raises(Crash):
        m.setattr(
            AgentService,
            "_start",
            lambda self, t, start=AgentService._start: (  # type: ignore[misc]
                crash() if len(runs(shared, t.id)) == 2 else start(self, t)
            ),
        )
        AgentService(shared, model).run(ticket_id)
    assert runs(shared, ticket_id) == [("scripted", "failed"), (RULES, "running")]
    asked = len(model.calls)
    service = AgentService(shared, model)
    service.run(ticket_id)
    ticket = service.store.get(ticket_id)
    assert ticket is not None and ticket.risk == "medium"
    assert (runs(shared, ticket_id)[1], len(model.calls)) == ((RULES, "done"), asked)


def test_a_change_still_needs_the_code_and_a_technician(shared: Runtime, make_ticket: Make) -> None:
    """The model proposes an unlock and then disappears. Its proposal goes, and the rules make their own."""
    model = locked_account_model()
    model.fail_at, model.unavailable = "draft", True
    service = AgentService(shared, model)
    with shared.pool.connection() as conn:  # as in test_baseline: word hashing doesn't find this pair
        conn.execute("INSERT INTO kb_related VALUES ('KB-032', 'KB-031', 0.8) ON CONFLICT DO NOTHING")
    ticket_id = make_ticket(who=MIRA)
    r = service.run(ticket_id)
    assert r.waiting_for == "identity"
    with shared.pool.connection() as conn:
        rows = conn.execute("SELECT status FROM pending_actions ORDER BY id").fetchall()
    assert [r["status"] for r in rows] == ["cancelled", "waiting_identity"]
    action = service.actions.open_for_ticket(ticket_id)
    technician, mira = service.deps.directory.get(TECHNICIAN), service.deps.directory.get(MIRA)
    assert action and technician and mira and mira.account_status == "locked"
    assert service.actions.verify_code(action.id, MIRA, sms_code(shared)) == "ok"
    waiting = service.resume(ticket_id)
    assert waiting is not None and waiting.waiting_for == "approval"
    service.actions.decide(action.id, technician, True, "Code confirmed.")
    done = service.resume(ticket_id)
    mira = service.deps.directory.get(MIRA)
    assert done and mira and (done.decision, mira.account_status) == ("resolve", "active")


def test_a_used_up_allowance_goes_straight_to_the_rules(shared: Runtime, make_ticket: Make) -> None:
    shared.settings.shared_key.tickets_per_day = 1
    model = ScriptedModel(tools=[search(), []], drafts=[draft("resolve", *GOOD)])
    service = AgentService(shared, model)
    first, second = make_ticket(VPN), make_ticket(VPN)
    service.run(first)
    asked = len(model.calls)
    service.run(second)
    assert runs(shared, first) == [("scripted", "done")]
    assert runs(shared, second) == [(RULES, "done")]
    assert len(model.calls) == asked
    with shared.pool.connection() as conn:
        conn.execute("UPDATE agent_runs SET started_at = started_at - interval '25 hours'")
    third = make_ticket(VPN)
    service.run(third)
    assert runs(shared, third) == [("scripted", "done")]


def test_after_a_failure_nobody_waits_for_the_model_for_a_while(shared: Runtime, make_ticket: Make) -> None:
    model = down("screen")
    service = AgentService(shared, model)
    first, second, third = make_ticket(VPN), make_ticket(VPN), make_ticket(VPN)
    service.run(first)
    service.run(second)
    assert model.calls == ["screen"]
    assert runs(shared, second) == [(RULES, "done")]
    with shared.pool.connection() as conn:
        conn.execute("UPDATE agent_runs SET finished_at = finished_at - interval '11 minutes'")
    model.fail_at = ""
    service.run(third)
    assert runs(shared, third) == [("scripted", "done")]


def test_other_writing_falls_back_too(shared: Runtime) -> None:
    def write(model: Any) -> str:
        if model.name != RULES:
            raise ModelUnavailable("the limit is used up")
        return str(model.name)

    assert AgentService(shared, ScriptedModel()).write_with(write) == RULES
    shared.settings = shared.settings.model_copy(update={"shared_key": SharedKeySettings()})
    with pytest.raises(ModelUnavailable):
        AgentService(shared, ScriptedModel()).write_with(write)


def test_the_evaluation_never_counts_the_rules_as_the_model(shared: Runtime, template: str) -> None:
    cases = load_cases(shared.settings.data_dir)[:3]
    with pytest.raises(EvaluationError):
        run_agent(Arm("dead", "Dead", shared.settings, model=down()), template, cases)


def test_a_high_risk_counts_even_without_a_reason() -> None:
    assert Screening().merge(Screening(risk="high")).risk == "high"
    assert Screening(risk="medium", reasons=["a"]).merge(Screening(reasons=["a", "b"])) == Screening(
        risk="medium", reasons=["a", "b"]
    )


def test_visitors_are_told_who_answers_and_where_the_text_goes(
    shared: Runtime,
    make_ticket: Make,
    login: Login,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ask() -> Any:
        return login("").get("/api/demo/shared-key").json()  # no sign-in needed

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert ask() is None  # no key, nothing to share
    monkeypatch.setenv("GOOGLE_API_KEY", "a-secret-key")
    name = ModelSettings().google_model
    fresh = {
        "model": name,
        "company": "Google",
        "left": 60,
        "per_day": 60,
        "answering": "model",
        "paused": False,
    }
    assert ask() == fresh
    model = down("screen")
    model.name = name  # type: ignore[misc]
    AgentService(shared, model).run(make_ticket(VPN))
    assert ask() == fresh | {"left": 59, "answering": "rules", "paused": True}
    assert "a-secret-key" not in str(ask())
    shared.settings = shared.settings.model_copy(update={"shared_key": SharedKeySettings()})
    assert ask() is None


def test_unavailable_is_a_model_error() -> None:
    assert issubclass(ModelUnavailable, ModelError)  # so every place that handles failures handles this one
