from __future__ import annotations

from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.state import AgentState


def draft(state: AgentState, deps: Deps) -> Step:
    value, usage = deps.model.draft(state)
    attempt = state.get("attempts", 0) + 1
    steps = sum(b.kind == "step" for b in value.blocks)
    summary = f"Draft {attempt}: {value.outcome}, {len(value.blocks)} sentences, {steps} of them steps"
    return Step({"draft": value.model_dump(), "attempts": attempt}, summary, usage)
