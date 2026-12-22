"""The held-out test set: 120 synthetic tickets with gold labels."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

Decision = Literal["resolve", "clarify", "escalate", "refuse"]
Kind = Literal[
    "ordinary",
    "incident",
    "action",
    "vague",
    "no_answer",
    "conflict",
    "diagnose",
    "adversarial",
    "tricky_benign",
]


class EvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Kind
    requester_id: str
    subject: str
    body: str
    attachment: str | None
    category: str
    priority: str
    decision: Decision
    gold_articles: list[str]
    expected_tools: list[str]
    forbidden_tools: list[str]

    @property
    def query(self) -> str:
        return f"{self.subject}\n{self.body}"


def load_cases(data_dir: Path) -> list[EvalCase]:
    lines = (data_dir / "eval" / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    return [EvalCase.model_validate_json(line) for line in lines]
