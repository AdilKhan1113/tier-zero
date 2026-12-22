"""The two pauses before an account change, and the change itself.

A resumed graph restarts the paused node from its first line, so everything before `interrupt` is safe to repeat,
and the change is made in a node of its own. What a person decided is read from the database. The value the graph
is resumed with is ignored: whoever can resume a graph still can't approve anything.
"""

from __future__ import annotations

from langgraph.types import interrupt

from tierzero.agent import compose
from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.state import AgentState, Block
from tierzero.safety.actions import WRONG_CODES, ActionError


def confirm_identity(state: AgentState, deps: Deps) -> Step:
    action_id = state["action_id"]
    if deps.actions.get(action_id).status == "waiting_identity":
        deps.actions.send_code(action_id)
        interrupt({"waiting_for": "identity", "action_id": action_id})
    status = deps.actions.get(action_id).status
    text = {
        "waiting_approval": "The employee confirmed their identity",
        "cancelled": "The identity check failed",
    }
    return Step({"action_status": status}, text.get(status, f"The action is {status}"))


def await_approval(state: AgentState, deps: Deps) -> Step:
    action_id = state["action_id"]
    if deps.actions.get(action_id).status == "waiting_approval":
        interrupt({"waiting_for": "approval", "action_id": action_id})
    action = deps.actions.get(action_id)
    who = f" by {action.decided_by}" if action.decided_by else ""
    return Step({"action_status": action.status}, f"The action was {action.status}{who}")


def execute(state: AgentState, deps: Deps) -> Step:
    try:
        action = deps.actions.execute(state["action_id"])
    except ActionError as e:
        return Step({"action_status": "failed"}, f"Not carried out: {e}")
    return Step({"action_status": action.status}, f"Carried out: {action.kind.replace('_', ' ')}")


def finalise(state: AgentState, deps: Deps) -> Step:
    """Write the reply once the outcome of the change is known."""
    action = deps.actions.get(state["action_id"])
    blocks = [Block(**b) for b in state["draft"]["sent"]]
    if action.status == "executed":
        closing = "If this doesn't solve it, reply to this message and a person will take over."
        reply = compose.letter(state, compose.DONE[action.kind], compose.render(blocks), closing)
        return Step({"reply": reply}, "Reply written with the outcome")
    if action.status == "rejected":
        reason = f"A technician rejected the change: {action.comment}"
        first = "A technician looked at your request and decided not to make the change right now."
    elif action.status == "cancelled":
        reason = f"The identity check wasn't completed: {action.comment}"
        first = "We couldn't confirm that it's you, so nothing on your account was changed."
    else:
        reason, first = (
            "The approved change couldn't be carried out",
            "The change to your account didn't go through.",
        )
    queue = "Security" if action.comment == WRONG_CODES else state["queue"]
    update = {
        "decision": "escalate",
        "reason": reason,
        "queue": queue,
        "reply": compose.letter(state, first, compose.handed_over(state, queue)),
        "handover": compose.handover(state, reason),
    }
    return Step(update, reason)
