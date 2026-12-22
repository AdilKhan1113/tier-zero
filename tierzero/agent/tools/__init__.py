"""The agent's tools. All of them read or propose. None of them changes an account."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import ValidationError

from tierzero.agent.tools.base import Tool, ToolContext, ToolResult
from tierzero.agent.tools.directory_lookup import DirectoryLookup
from tierzero.agent.tools.followup import CreateFollowup
from tierzero.agent.tools.kb_search import KbSearch
from tierzero.agent.tools.propose_change import ProposePasswordReset, ProposeUnlock
from tierzero.agent.tools.read_report import ParseDiagnoseReport
from tierzero.agent.tools.ticket_history import SimilarTickets

TOOLS: dict[str, Tool[Any]] = {
    t.name: t
    for t in (
        KbSearch(),
        SimilarTickets(),
        DirectoryLookup(),
        ParseDiagnoseReport(),
        ProposeUnlock(),
        ProposePasswordReset(),
        CreateFollowup(),
    )
}


def run_tool(ctx: ToolContext, name: str, args: dict[str, Any]) -> ToolResult:
    """Validate the arguments and run the tool. Bad calls come back as a message, not as an exception."""
    tool = TOOLS.get(name)
    if tool is None:
        return ToolResult(text=f"There is no tool called {name[:40]}.", summary="Unknown tool", ok=False)
    try:
        parsed = tool.args.model_validate(args)
    except ValidationError as e:
        fields = ", ".join(str(err["loc"][0]) for err in e.errors() if err["loc"])
        return ToolResult(
            text=f"Invalid arguments: {fields}.", summary=f"{name}: invalid arguments", ok=False
        )
    return tool.run(ctx, parsed)


def langchain_tools() -> list[StructuredTool]:
    """Names, descriptions and schemas for the model. Calls are run by `run_tool`, never by LangChain."""
    return [
        StructuredTool.from_function(
            func=lambda **_: "", name=t.name, description=t.description, args_schema=t.args
        )
        for t in TOOLS.values()
    ]


__all__ = ["TOOLS", "Tool", "ToolContext", "ToolResult", "langchain_tools", "run_tool"]
