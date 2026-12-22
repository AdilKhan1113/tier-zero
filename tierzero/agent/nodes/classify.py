from __future__ import annotations

from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.state import AgentState


def classify(state: AgentState, deps: Deps) -> Step:
    value, usage = deps.model.classify(state)
    summary = f"{value.category}, {value.priority}, {value.system} ({value.confidence} confidence)"
    return Step({"classification": value.model_dump()}, summary, usage, value.model_dump())
