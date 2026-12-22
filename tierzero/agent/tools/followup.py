from __future__ import annotations

from datetime import timedelta

from pydantic import BaseModel, Field

from tierzero.agent.tools.base import Tool, ToolContext, ToolResult


class CreateFollowupArgs(BaseModel):
    days: int = Field(description="In how many days to look at the ticket again, from 1 to 14.")
    note: str = Field(description="What to check then, in one sentence.")


class CreateFollowup(Tool[CreateFollowupArgs]):
    name = "create_followup"
    description = (
        "Set a reminder on this ticket for the IT team, for example to check that a delivery arrived."
    )
    args = CreateFollowupArgs

    def run(self, ctx: ToolContext, args: CreateFollowupArgs) -> ToolResult:
        days = min(max(args.days, 1), 14)
        with ctx.directory.pool.connection() as conn:
            conn.execute(
                "INSERT INTO followups (ticket_id, kind, due_at, note) VALUES (%s, 'note', now() + %s, %s) "
                "ON CONFLICT DO NOTHING",
                (ctx.ticket_id, timedelta(days=days), args.note.strip()[:300]),
            )
        return ToolResult(
            text=f"Reminder set for {days} days from now.", summary=f"Reminder in {days} days: {args.note}"
        )
