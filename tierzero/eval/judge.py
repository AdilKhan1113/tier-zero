"""A second model checks finished answers against their sources. Its prompt is agent/prompts/<version>/judge.md."""

from __future__ import annotations

from pydantic import BaseModel

from tierzero.agent.context import evidence_text
from tierzero.agent.model import Answer, LLMAgentModel, blocks_text, build_chat
from tierzero.agent.state import Block, BlockCheck, Evidence
from tierzero.config import Settings


class JudgeAnswer(BaseModel):
    checks: list[BlockCheck]


class Judge:
    def __init__(self, model: LLMAgentModel) -> None:
        self.model = model

    @property
    def name(self) -> str:
        return self.model.name

    def check(self, question: str, blocks: list[Block], items: list[Evidence]) -> Answer[list[BlockCheck]]:
        """The judge sees every source the agent had, so a claim with the wrong citation is told from an invented one."""
        text = f"{evidence_text(items)}\n\n{question}\n\nThe reply:\n{blocks_text(blocks)}"
        answer, usage = self.model.ask("judge", JudgeAnswer, text)
        return Answer(answer.checks, usage)


def build_judge(settings: Settings) -> Judge | None:
    """None without an LLM. A rule-based judge would only repeat what the agent's own check already does."""
    provider = settings.judge.resolved_provider()
    if provider == "baseline":
        return None
    chat = build_chat(settings.judge)
    return Judge(
        LLMAgentModel(
            chat,
            settings.judge.model_name(),
            prompt_version=settings.model.prompt_version,
            cache=provider == "anthropic",
        )
    )
