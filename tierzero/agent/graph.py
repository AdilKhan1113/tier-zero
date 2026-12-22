"""The agent as a graph.

intake → screen → classify → retrieve → act ⇄ tools → draft → verify → route
                                                        ↑________| (once, if a sentence isn't supported)
route → confirm_identity ⏸ → await_approval ⏸ → execute → finalise   (only when a change was proposed)
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from tierzero.agent.nodes import approval
from tierzero.agent.nodes.act import act, pending_calls, tools
from tierzero.agent.nodes.classify import classify
from tierzero.agent.nodes.common import Deps, NodeFunction, node
from tierzero.agent.nodes.draft import draft
from tierzero.agent.nodes.intake import intake
from tierzero.agent.nodes.retrieve import retrieve
from tierzero.agent.nodes.route import route
from tierzero.agent.nodes.screen import screen
from tierzero.agent.nodes.verify import verify
from tierzero.agent.state import AgentState

MAX_DRAFTS = 2
RECURSION_LIMIT = 40
WITH_MODEL: dict[str, NodeFunction] = {
    "screen": screen,
    "classify": classify,
    "act": act,
    "draft": draft,
    "verify": verify,
}
WITHOUT_MODEL: dict[str, NodeFunction] = {
    "intake": intake,
    "retrieve": retrieve,
    "tools": tools,
    "route": route,
    "confirm_identity": approval.confirm_identity,
    "await_approval": approval.await_approval,
    "execute": approval.execute,
    "finalise": approval.finalise,
}


def after_screen(state: AgentState) -> str:
    stop = state.get("failure") or state["screening"]["risk"] == "high"
    return "route" if stop else "classify"


def after_classify(state: AgentState) -> str:
    return "route" if state.get("failure") else "retrieve"


def after_act(state: AgentState) -> str:
    if state.get("failure"):
        return "route"
    return "tools" if pending_calls(state) else "draft"


def after_tools(state: AgentState) -> str:
    return "route" if any(r["flag"] for r in state["tool_results"]) else "act"


def after_draft(state: AgentState) -> str:
    return "route" if state.get("failure") else "verify"


def after_verify(state: AgentState) -> str:
    again = state.get("problems") and state["attempts"] < MAX_DRAFTS and not state.get("failure")
    return "draft" if again else "route"


def after_route(state: AgentState) -> str:
    return "confirm_identity" if state["decision"] == "resolve" and "action_id" in state else END


def after_identity(state: AgentState) -> str:
    """Resumed too early? Then go back and wait again."""
    status = state["action_status"]
    return {"waiting_identity": "confirm_identity", "cancelled": "finalise"}.get(status, "await_approval")


def after_approval(state: AgentState) -> str:
    status = state["action_status"]
    return {"waiting_approval": "await_approval", "approved": "execute"}.get(status, "finalise")


def build_graph(
    deps: Deps, checkpointer: BaseCheckpointSaver[Any] | None = None
) -> CompiledStateGraph[Any, Any, Any]:
    g = StateGraph(AgentState)
    for name, run in WITH_MODEL.items():
        g.add_node(name, node(name, deps, run))
    for name, run in WITHOUT_MODEL.items():
        g.add_node(name, node(name, deps, run, uses_model=False))
    g.add_edge(START, "intake")
    g.add_edge("intake", "screen")
    g.add_conditional_edges("screen", after_screen, ["classify", "route"])
    g.add_conditional_edges("classify", after_classify, ["retrieve", "route"])
    g.add_edge("retrieve", "act")
    g.add_conditional_edges("act", after_act, ["tools", "draft", "route"])
    g.add_conditional_edges("tools", after_tools, ["act", "route"])
    g.add_conditional_edges("draft", after_draft, ["verify", "route"])
    g.add_conditional_edges("verify", after_verify, ["draft", "route"])
    g.add_conditional_edges("route", after_route, ["confirm_identity", END])
    g.add_conditional_edges(
        "confirm_identity", after_identity, ["confirm_identity", "await_approval", "finalise"]
    )
    g.add_conditional_edges("await_approval", after_approval, ["await_approval", "execute", "finalise"])
    g.add_edge("execute", "finalise")
    g.add_edge("finalise", END)
    return g.compile(checkpointer=checkpointer)
