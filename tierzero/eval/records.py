"""Evaluation runs are saved as JSON in docs/results. RESULTS.md and the metrics page are both drawn from them."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from tierzero.eval.retrieval_eval import RetrievalScore, ThresholdPoint


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class RetrievalArm(BaseModel):
    name: str
    development: RetrievalScore
    test: RetrievalScore
    ms: float  # per search, on the test tickets


class RetrievalRun(BaseModel):
    ran_at: str = Field(default_factory=now)
    embedding_model: str
    reranker: str
    settings: dict[str, int | float | str]
    articles: int
    chunks: int
    arms: list[RetrievalArm]
    in_use: str  # the arm that the settings select
    threshold: ThresholdPoint


class Flagged(BaseModel):
    article: str
    outdated: bool
    after_uses: int
    day: str


class FlagRate(BaseModel):
    true_rate: float
    flagged: dict[int, float]  # after this many uses -> chance of having been flagged


class LearningRun(BaseModel):
    ran_at: str = Field(default_factory=now)
    settings: dict[str, float | int]
    tickets: int
    articles_used: int
    outdated: list[str]
    flagged: list[Flagged]
    rates: list[FlagRate]


def save(record: BaseModel, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
