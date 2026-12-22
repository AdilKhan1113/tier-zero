"""What the nodes share: their dependencies, and a wrapper that times, budgets and traces each one."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from tierzero.agent.model import AgentModel, ModelError, ModelUnavailable
from tierzero.agent.state import AgentState, Usage
from tierzero.config import LimitSettings
from tierzero.mockdir.directory import Directory
from tierzero.retrieval.search import Retriever
from tierzero.safety.actions import ActionService


@dataclass
class Deps:
    model: AgentModel
    retriever: Retriever
    directory: Directory
    actions: ActionService
    limits: LimitSettings
    verify: bool = True  # switched off only by the evaluation, to measure what verification is worth


@dataclass
class Step:
    """What a node returns: the state it changes, what the model used, and a line for the trace."""

    update: dict[str, Any]
    summary: str
    usage: Usage = field(default_factory=lambda: Usage())
    detail: dict[str, Any] = field(default_factory=dict)


NodeFunction = Callable[[AgentState, Deps], Step]


class GraphNode(Protocol):
    """The shape LangGraph expects of a node."""

    def __call__(self, state: AgentState) -> dict[str, Any]: ...


def over_budget(state: AgentState, limits: LimitSettings) -> str:
    """Why this ticket has to stop, or an empty string."""
    used = state.get("usage", {})
    if used.get("input_tokens", 0) + used.get("output_tokens", 0) > limits.max_tokens_per_ticket:
        return "The ticket used up its token budget"
    if used.get("seconds", 0.0) > limits.max_seconds_per_ticket:
        return "The ticket took too long"
    return ""


def node(name: str, deps: Deps, run: NodeFunction, *, uses_model: bool = True) -> GraphNode:
    """Wrap a node. A model failure or a spent budget sets `failure`, and the graph then goes to a person.

    Only ModelError is caught. LangGraph pauses a graph by raising an exception, and catching that would
    silently skip an approval.
    """

    def wrapped(state: AgentState) -> dict[str, Any]:
        started = time.perf_counter()
        stop = over_budget(state, deps.limits) if uses_model else ""
        if stop:
            step = Step({"failure": stop}, stop)
        else:
            try:
                step = run(state, deps)
            except ModelError as e:
                failure = {
                    "failure": f"The model failed: {e}",
                    "unavailable": isinstance(e, ModelUnavailable),
                }
                step = Step(failure, f"Model failure: {e}")
        seconds = time.perf_counter() - started
        entry = {
            "node": name,
            "at": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "ms": round(seconds * 1000),
            "summary": step.summary,
            "detail": step.detail,
            "usage": step.usage,
        }
        usage: dict[str, Any] = {**step.usage, "seconds": seconds}
        return {**step.update, "usage": usage, "trace": [entry]}

    return wrapped
