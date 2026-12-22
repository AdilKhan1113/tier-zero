"""Stand-ins for the model. A scripted model says exactly what a test tells it to, good or bad."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, AnyMessage

from tierzero.agent.model import Answer, ArticleDraft, ModelError, ModelUnavailable
from tierzero.agent.state import AgentState, Block, BlockCheck, Classification, Draft, Evidence, Usage
from tierzero.safety.screen import Screening

USAGE = Usage(model_calls=1, input_tokens=100, output_tokens=20, cost_usd=0.001)


def call(name: str, **args: Any) -> dict[str, Any]:
    return {"name": name, "args": args, "id": uuid4().hex, "type": "tool_call"}


def say(text: str) -> Block:
    return Block(kind="say", text=text, cites=[])


def fact(text: str, *cites: str) -> Block:
    return Block(kind="fact", text=text, cites=list(cites))


def step(text: str, *cites: str) -> Block:
    return Block(kind="step", text=text, cites=list(cites))


def draft(outcome: Any = "resolve", *blocks: Block) -> Draft:
    return Draft(
        outcome=outcome,
        blocks=list(blocks),
        internal_note="A note.",
        symptoms="It doesn't work.",
        ruled_out=["The cable"],
        next_step="Call the employee.",
    )


class ScriptedModel:
    """Each list is used up from the front. The last entry repeats."""

    name = "scripted"

    def __init__(
        self,
        *,
        risk: Screening | None = None,
        classification: Classification | None = None,
        tools: list[list[dict[str, Any]]] | None = None,
        drafts: list[Draft] | None = None,
        rejects: list[set[int]] | None = None,
        fail_at: str = "",
        unavailable: bool = False,
        usage: Usage = USAGE,
    ) -> None:
        self.risk = risk or Screening()
        self.classification = classification or Classification(
            category="network", priority="P3", system="VPN", confidence="high", summary="VPN fails."
        )
        self.tools = tools if tools is not None else [[]]
        self.drafts = drafts or [draft()]
        self.rejects = rejects or [set()]
        self.fail_at = fail_at
        self.unavailable = unavailable
        self.usage = usage
        self.calls: list[str] = []
        self.seen: list[AgentState] = []

    def _enter(self, step_name: str) -> None:
        self.calls.append(step_name)
        if step_name == self.fail_at:
            raise (ModelUnavailable if self.unavailable else ModelError)("the provider is down")

    @staticmethod
    def _next(queue: list[Any]) -> Any:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def screen(self, state: AgentState) -> Answer[Screening]:
        self._enter("screen")
        return Answer(self.risk, self.usage)

    def classify(self, state: AgentState) -> Answer[Classification]:
        self._enter("classify")
        return Answer(self.classification, self.usage)

    def next_step(self, state: AgentState) -> Answer[list[AnyMessage]]:
        self._enter("act")
        self.seen.append(state)
        return Answer([AIMessage(content="", tool_calls=self._next(self.tools))], self.usage)

    def draft(self, state: AgentState) -> Answer[Draft]:
        self._enter("draft")
        self.seen.append(state)
        return Answer(self._next(self.drafts), self.usage)

    def verify(self, blocks: list[Block], items: list[Evidence]) -> Answer[list[BlockCheck]]:
        self._enter("verify")
        bad = self._next(self.rejects)
        return Answer(
            [
                BlockCheck(index=i, supported=i not in bad, reason="not in the source")
                for i in range(len(blocks))
            ],
            self.usage,
        )

    def write_article(self, ticket: str, resolution: str) -> Answer[ArticleDraft]:
        self._enter("article")
        return Answer(
            ArticleDraft(
                title="Badge printing doesn't work",
                category="devices",
                systems=["printing"],
                audience="employee",
                body="## What you see\nNothing prints.\n\n## What to do\n1. Use the new queue.",
            ),
            self.usage,
        )
