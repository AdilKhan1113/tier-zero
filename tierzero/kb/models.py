"""Knowledge base types."""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Audience = Literal["employee", "technician"]


class Article(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^KB-\d{3,}$")
    title: str
    category: str
    systems: list[str]
    last_reviewed: date
    owner_team: str
    audience: Audience
    body: str

    def content_hash(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


class Chunk(BaseModel):
    article_id: str
    section: int
    heading_path: list[str]
    text: str

    @property
    def id(self) -> str:
        return f"{self.article_id}#{self.section}"

    @property
    def ref(self) -> str:
        """The citation shown to people: KB-032 §3."""
        return f"{self.article_id} §{self.section}"


class RetrievedChunk(BaseModel):
    """A chunk with its article's metadata and the scores that got it here."""

    id: str
    article_id: str
    section: int
    title: str
    heading_path: list[str]
    text: str
    category: str
    systems: list[str]
    audience: Audience
    last_reviewed: date
    flagged: bool = False  # keeps failing, see learning/staleness.py
    score: float = 0.0
    similarity: float = 0.0
    vector_rank: int | None = None
    keyword_rank: int | None = None
    rerank_score: float | None = None

    @property
    def ref(self) -> str:
        return f"{self.article_id} §{self.section}"
