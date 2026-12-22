from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from tierzero.agent.tools.base import Tool, ToolContext, ToolResult


class KbSearchArgs(BaseModel):
    query: str = Field(description="What to look for, in the words an article would use.")
    category: Literal["any", "accounts", "networking", "devices", "m365", "security", "policies"] = Field(
        description="Only search one category of articles, or 'any'."
    )


class KbSearch(Tool[KbSearchArgs]):
    name = "kb_search"
    description = "Search the knowledge base articles that employees may read. Use it when the articles you have don't answer the ticket."
    args = KbSearchArgs

    def run(self, ctx: ToolContext, args: KbSearchArgs) -> ToolResult:
        category = None if args.category == "any" else args.category
        found = ctx.retriever.search(args.query, audience="employee", category=category)
        text = "\n\n".join(
            f"[{c.ref}] {c.title} (reviewed {c.last_reviewed})\n{c.text}" for c in found.chunks
        )
        refs = ", ".join(c.ref for c in found.chunks) or "nothing"
        return ToolResult(
            text=text or "No article matches.",
            summary=f"Searched for “{args.query}”: {refs}",
            ok=bool(found.chunks),
            chunks=found.chunks,
            conflicts=found.conflicts,
            confidence=found.confidence,
        )
