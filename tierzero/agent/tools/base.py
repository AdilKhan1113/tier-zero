"""What every tool shares: its result type and the context it runs in."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from tierzero.kb.models import RetrievedChunk
from tierzero.mockdir.directory import Directory
from tierzero.retrieval.search import Conflict, Retriever
from tierzero.safety.actions import ActionService


@dataclass
class ToolContext:
    """The ticket the agent is working on. Tools take identity from here, never from the model."""

    ticket_id: int
    requester_id: str
    attachments: list[dict[str, str]]
    retriever: Retriever
    directory: Directory
    actions: ActionService


@dataclass
class ToolResult:
    text: str  # what the model reads, fenced as untrusted data by the tools node
    summary: str  # one line for the trace and the technician
    ok: bool = True
    data: dict[str, Any] = field(default_factory=dict)
    chunks: list[RetrievedChunk] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    confidence: float = 0.0
    flag: str = ""  # a safety problem: the ticket goes to Security


class Tool[Args: BaseModel]:
    name: str
    description: str
    args: type[Args]

    def run(self, ctx: ToolContext, args: Args) -> ToolResult:
        raise NotImplementedError
