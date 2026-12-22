from __future__ import annotations

from pydantic import BaseModel, Field

from tierzero.agent.tools.base import Tool, ToolContext, ToolResult
from tierzero.safety.redact import redact


class SimilarTicketsArgs(BaseModel):
    query: str = Field(description="The problem in a few words.")


class SimilarTickets(Tool[SimilarTicketsArgs]):
    name = "similar_tickets"
    description = "Find past tickets like this one and how they were resolved. Useful for a hint. Not something a reply may cite."
    args = SimilarTicketsArgs

    def run(self, ctx: ToolContext, args: SimilarTicketsArgs) -> ToolResult:
        found = ctx.retriever.similar_tickets(args.query)
        lines = [
            f"{t.id} ({t.category}, {t.outcome}, articles: {', '.join(t.article_ids) or 'none'}): "
            f"{redact(t.subject)}. Resolution: {redact(t.resolution)}"
            for t in found
        ]
        return ToolResult(
            text="\n".join(lines), summary=f"Similar past tickets: {', '.join(t.id for t in found)}"
        )
