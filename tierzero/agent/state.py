"""What the graph carries from node to node. Everything in it is JSON, so any checkpoint can be resumed."""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AnyMessage
from pydantic import BaseModel

Category = Literal["accounts", "network", "devices", "m365", "security", "general"]
Priority = Literal["P1", "P2", "P3", "P4"]
Decision = Literal["resolve", "clarify", "escalate", "refuse"]
CATEGORIES: tuple[Category, ...] = ("accounts", "network", "devices", "m365", "security", "general")
QUEUES: dict[Category, str] = {
    "accounts": "Accounts",
    "network": "Network",
    "devices": "Devices",
    "m365": "M365",
    "security": "Security",
    "general": "Service Desk",
}


class Classification(BaseModel):
    category: Category
    priority: Priority
    system: str
    confidence: Literal["low", "medium", "high"]
    summary: str


class Block(BaseModel):
    """One sentence or one step of the reply. `say` is for courtesy and questions and may not state facts."""

    kind: Literal["say", "fact", "step"]
    text: str
    cites: list[str]


class Draft(BaseModel):
    outcome: Literal["resolve", "clarify", "escalate"]
    blocks: list[Block]
    internal_note: str
    symptoms: str
    ruled_out: list[str]
    next_step: str


class BlockCheck(BaseModel):
    index: int
    supported: bool
    reason: str


class Evidence(BaseModel):
    """Something a sentence may cite: a section of an article, or the result of a tool."""

    ref: str  # "KB-032 §4", "DIRECTORY" or "DIAGNOSE"
    title: str
    text: str


class Usage(TypedDict, total=False):
    model_calls: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost_usd: float
    seconds: float


def add_usage(a: Usage, b: Usage) -> Usage:
    total: dict[str, Any] = dict(a)
    for key, value in b.items():
        total[key] = total.get(key, 0) + value
    return total  # type: ignore[return-value]


class Requester(TypedDict):
    employee_id: str
    first_name: str
    location: str
    department: str
    title: str


class AgentState(TypedDict, total=False):
    # input
    ticket_id: int
    requester_id: str
    subject: str
    body: str
    earlier: list[dict[str, str]]  # previous messages on this ticket: {author, body}
    attachments: list[dict[str, str]]  # {name, content}
    screened_before: dict[str, Any]  # what an abandoned run of the same text had found
    # working memory
    requester: Requester
    text: str  # cleaned and redacted: the only version a model sees
    screening: dict[str, Any]
    classification: dict[str, Any]
    known_issue: bool
    chunks: list[dict[str, Any]]
    confidence: float
    conflicts: list[dict[str, str]]
    messages: Annotated[list[AnyMessage], operator.add]
    tool_results: Annotated[list[dict[str, Any]], operator.add]
    draft: dict[str, Any]
    attempts: int
    problems: list[dict[str, Any]]  # what verification rejected in the latest draft
    failure: str  # why the agent had to stop early
    unavailable: bool  # it stopped because the model can't be reached, not because of this ticket
    # outcome
    decision: Decision
    reason: str
    queue: str
    reply: str
    note: str
    handover: dict[str, Any]
    action_id: int
    action_status: str
    # bookkeeping
    usage: Annotated[Usage, add_usage]
    trace: Annotated[list[dict[str, Any]], operator.add]
