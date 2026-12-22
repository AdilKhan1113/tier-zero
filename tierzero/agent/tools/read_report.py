from __future__ import annotations

from pydantic import BaseModel, Field

from tierzero.agent.tools.base import Tool, ToolContext, ToolResult
from tierzero.agent.tools.diagnose import parse_diagnose_report


class ParseReportArgs(BaseModel):
    attachment: str = Field(description="File name of the attached Diagnose report.")


class ParseDiagnoseReport(Tool[ParseReportArgs]):
    name = "parse_diagnose_report"
    description = "Read an attached report from Diagnose, our network troubleshooter, and get its finding."
    args = ParseReportArgs

    def run(self, ctx: ToolContext, args: ParseReportArgs) -> ToolResult:
        content = next((a["content"] for a in ctx.attachments if a["name"] == args.attachment), None)
        if content is None:
            return ToolResult(
                text="There is no attachment with that name.", summary="No such attachment", ok=False
            )
        try:
            report = parse_diagnose_report(content)
        except ValueError as e:
            return ToolResult(text=str(e), summary=str(e), ok=False)
        return ToolResult(
            text=report.text(),
            summary=f"Diagnose: {report.finding.lower()} ({report.confidence:.0%})",
            data=report.model_dump(),
        )
