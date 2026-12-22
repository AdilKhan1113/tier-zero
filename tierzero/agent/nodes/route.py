"""Decide what happens to the ticket. The model suggests, these rules decide."""

from __future__ import annotations

from typing import Any, NamedTuple

from tierzero.agent import compose
from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.state import QUEUES, AgentState, Block, Decision

MAX_CLARIFICATIONS = 2


class Verdict(NamedTuple):
    decision: Decision
    reason: str
    blocks: list[Block]


def usable_blocks(state: AgentState) -> tuple[list[Block], str]:
    """The draft without its unsupported sentences, or the reason why it can't be used at all.

    A missing sentence is fine. A missing step can make the rest of a procedure wrong, so that ends the draft.
    """
    problems = state.get("problems", [])
    blocks = [Block(**b) for b in state.get("draft", {}).get("blocks", [])]
    if any(p["kind"] == "step" for p in problems):
        return [], "A step in the drafted reply isn't supported by our articles"
    bad = {p["index"] for p in problems}
    kept = [b for i, b in enumerate(blocks) if i not in bad]
    if bad and not any(b.cites for b in kept):
        return [], "The drafted reply isn't supported by our articles"
    return kept, ""


def decide(state: AgentState, min_relevance: float) -> Verdict:
    screening = state.get("screening", {})
    flags = [r["flag"] for r in state.get("tool_results", []) if r["flag"]]
    if screening.get("risk") == "high" or flags:
        reasons = screening.get("reasons", []) + flags
        return Verdict("refuse", "Possible social engineering: " + "; ".join(reasons), [])
    if state.get("failure"):
        return Verdict("escalate", state["failure"], [])
    draft, c = state["draft"], state["classification"]
    blocks, unusable = usable_blocks(state)
    if c["category"] == "security" and c["priority"] == "P1":
        return Verdict("escalate", "Security incident: needs a person now", blocks)
    if draft["outcome"] == "clarify":
        asked = sum(m["author"] == "agent" for m in state.get("earlier", []))
        questions = [b for b in blocks if not b.cites]
        if asked >= MAX_CLARIFICATIONS:
            return Verdict("escalate", f"Still unclear after {asked} rounds of questions", [])
        if questions:
            return Verdict("clarify", "The ticket is too unclear to answer", blocks)
        return Verdict("escalate", "The ticket is unclear, and the agent had no question to ask", [])
    if draft["outcome"] == "escalate":
        return Verdict("escalate", "Our articles don't answer this", [])
    if unusable:
        return Verdict("escalate", unusable, [])
    supported_by_tool = "action_id" in state or any(
        r["ok"] and r["tool"] == "parse_diagnose_report" for r in state.get("tool_results", [])
    )
    if state.get("confidence", 0.0) < min_relevance and not supported_by_tool:
        return Verdict("escalate", "No article is a close enough match", [])
    if not any(b.cites for b in blocks):
        return Verdict("escalate", "The drafted reply cites nothing", [])
    flagged = {c["article_id"] for c in state.get("chunks", []) if c.get("flagged")}
    relied_on = sorted(flagged & {ref.split(" ")[0] for b in blocks for ref in b.cites})
    if relied_on:
        # It has failed too often to be sent out again without a person looking at it.
        return Verdict("escalate", f"{', '.join(relied_on)} is flagged because it keeps failing", [])
    return Verdict("resolve", "Answered from our articles", blocks)


def route(state: AgentState, deps: Deps) -> Step:
    verdict = decide(state, deps.retriever.cfg.min_relevance)
    decision, reason, blocks = verdict
    update: dict[str, Any] = {"decision": decision, "reason": reason}
    c = dict(state.get("classification", {}))
    if decision == "refuse":
        c |= {"category": "security", "priority": "P2"}
        c.setdefault("system", "unknown")
        update["classification"] = c
    queue = QUEUES.get(c.get("category", "general"), "Service Desk")
    update["queue"] = queue
    if "action_id" in state and decision != "resolve":
        deps.actions.cancel(state["action_id"], "the ticket went to a technician")
        update["action_status"] = "cancelled"

    if decision == "resolve":
        closing = "If this doesn't solve it, reply to this message and a person will take over."
        update["reply"] = compose.letter(state, compose.render(blocks), closing)
    elif decision == "clarify":
        closing = "Reply to this message with the answers and I'll carry on."
        update["reply"] = compose.letter(
            state, "I need a bit more to go on.", compose.render(blocks), closing
        )
    elif decision == "refuse":
        update["reply"] = compose.letter(state, compose.REFUSAL)
    else:
        merged: AgentState = {**state, **update}  # type: ignore[typeddict-item]
        update["reply"] = compose.letter(state, compose.render(blocks), compose.handed_over(merged, queue))
    update["handover"] = compose.handover(state, reason)
    update["note"] = state.get("draft", {}).get("internal_note", "")
    detail = {"queue": queue, "sources": compose.sources(state, blocks)}
    update["draft"] = {**state.get("draft", {}), "sent": [b.model_dump() for b in blocks]}
    return Step(update, f"{decision.capitalize()}: {reason}", detail=detail)
