"""The tool loop: the model asks for tools, our code runs them, and the results go back fenced as data."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.nodes.retrieve import merge_chunks
from tierzero.agent.state import AgentState
from tierzero.agent.tools import ToolContext, run_tool
from tierzero.safety.untrusted import fence


def pending_calls(state: AgentState) -> list[Any]:
    last = state["messages"][-1] if state.get("messages") else None
    return list(last.tool_calls) if isinstance(last, AIMessage) else []


def act(state: AgentState, deps: Deps) -> Step:
    messages, usage = deps.model.next_step(state)
    last = messages[-1]
    names = [c["name"] for c in last.tool_calls] if isinstance(last, AIMessage) else []
    used = len(state.get("tool_results", []))
    update: dict[str, Any] = {"messages": messages}
    if used + len(names) > deps.limits.max_tool_calls:
        update["failure"] = f"The agent wanted more than {deps.limits.max_tool_calls} tool calls"
        return Step(update, update["failure"], usage)
    return Step(update, f"Next: {', '.join(names)}" if names else "Nothing more to check", usage)


def tools(state: AgentState, deps: Deps) -> Step:
    ctx = ToolContext(
        ticket_id=state["ticket_id"],
        requester_id=state["requester_id"],
        attachments=state.get("attachments", []),
        retriever=deps.retriever,
        directory=deps.directory,
        actions=deps.actions,
    )
    chunks, conflicts = state.get("chunks", []), list(state.get("conflicts", []))
    confidence = state.get("confidence", 0.0)
    results: list[dict[str, Any]] = []
    messages = []
    update: dict[str, Any] = {}
    for call in pending_calls(state):
        r = run_tool(ctx, call["name"], call["args"])
        chunks = merge_chunks(chunks, [c.model_dump(mode="json") for c in r.chunks])
        conflicts += [c.model_dump() for c in r.conflicts if c.model_dump() not in conflicts]
        confidence = max(confidence, r.confidence)
        results.append(
            {
                "tool": call["name"],
                "args": call["args"],
                "ok": r.ok,
                "text": r.text,
                "summary": r.summary,
                "data": r.data,
                "refs": [c.id for c in r.chunks],
                "flag": r.flag,
            }
        )
        messages.append(ToolMessage(content=fence(call["name"], r.text), tool_call_id=call["id"]))
        if "action_id" in r.data:
            update["action_id"] = r.data["action_id"]
    update |= {
        "messages": messages,
        "tool_results": results,
        "chunks": chunks,
        "conflicts": conflicts,
        "confidence": confidence,
    }
    calls = [{k: r[k] for k in ("tool", "args", "ok", "summary")} for r in results]
    return Step(update, "; ".join(r["summary"] for r in results), detail={"calls": calls})
