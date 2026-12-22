"""Tools that propose an account change. They write a proposal and nothing else: no tool can carry one out."""

from __future__ import annotations

from pydantic import BaseModel, Field

from tierzero.agent.tools.base import Tool, ToolContext, ToolResult
from tierzero.safety.actions import ActionError, ActionKind


class ProposeArgs(BaseModel):
    employee_id: str = Field(description="The requester's own employee id.")
    reason: str = Field(
        description="Why the change is needed, in one sentence, for the technician who decides."
    )


class _Propose(Tool[ProposeArgs]):
    kind: ActionKind
    args = ProposeArgs

    def run(self, ctx: ToolContext, args: ProposeArgs) -> ToolResult:
        if args.employee_id.strip().upper() != ctx.requester_id:
            return ToolResult(
                text="Refused: a change can only be proposed for the requester's own account.",
                summary=f"Refused to propose a change for {args.employee_id}: not the requester",
                ok=False,
                flag="The agent was led to change someone else's account",
            )
        try:
            action = ctx.actions.propose(
                ctx.ticket_id, self.kind, ctx.requester_id, ctx.requester_id, args.reason.strip()[:300]
            )
        except ActionError as e:
            return ToolResult(text=str(e), summary=str(e), ok=False)
        return ToolResult(
            text="Proposed. Nothing has changed yet: the employee has to confirm their identity and a technician has to approve.",
            summary=f"Proposed: {self.kind.replace('_', ' ')} for {ctx.requester_id}",
            data={"action_id": action.id, "kind": self.kind},
        )


class ProposeUnlock(_Propose):
    name = "propose_unlock"
    description = "Propose unlocking the requester's own locked account. Call directory_lookup first. A technician decides."
    kind = "unlock"


class ProposePasswordReset(_Propose):
    name = "propose_password_reset"
    description = "Propose a password reset for the requester's own account. Only when they can't reset it themselves. A technician decides."
    kind = "password_reset"
