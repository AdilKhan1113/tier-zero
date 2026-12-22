"""Settings: `tierzero.toml` first, then environment variables on top."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

ROOT = Path(os.environ.get("TIERZERO_ROOT", Path(__file__).resolve().parents[1]))
Resolved = Literal["anthropic", "google", "ollama", "baseline"]
Provider = Literal["auto"] | Resolved


class ModelSettings(BaseModel):
    provider: Provider = "auto"
    anthropic_model: str = "claude-opus-5-6"
    google_model: str = "gemini-3.5-flash-lite"
    google_requests_per_minute: float = Field(default=10, gt=0)
    ollama_model: str = "qwen3:4b-instruct"
    ollama_url: str = "http://localhost:11434"
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    max_tokens: int = 8000
    prompt_version: str = "v1"

    def resolved_provider(self) -> Resolved:
        if self.provider != "auto":
            return self.provider
        if os.environ.get("ANTHROPIC_API_KEY"):
            return "anthropic"
        return "google" if os.environ.get("GOOGLE_API_KEY") else "baseline"

    def model_name(self) -> str:
        return {
            "anthropic": self.anthropic_model,
            "google": self.google_model,
            "ollama": self.ollama_model,
            "baseline": "rule-based baseline (no LLM)",
        }[self.resolved_provider()]


class RetrievalSettings(BaseModel):
    embedding_model: str = "all-MiniLM-L6-v2"
    reranker: str = "none"
    mode: Literal["vector", "keyword", "hybrid"] = "hybrid"
    candidates: int = 20
    top_k: int = 5
    rrf_k: int = 60
    min_relevance: float = 0.43


class ChunkingSettings(BaseModel):
    target_tokens: int = 500
    min_tokens: int = 80
    overlap_tokens: int = 50


class LimitSettings(BaseModel):
    max_tool_calls: int = 8
    max_tokens_per_ticket: int = 120_000
    max_seconds_per_ticket: float = 180.0


class SharedKeySettings(BaseModel):
    """One key for everybody who opens the page. When the model can't answer, the rules do."""

    enabled: bool = False
    tickets_per_day: int = Field(default=60, ge=0)
    pause_minutes: int = Field(default=10, ge=0)


class StalenessSettings(BaseModel):
    failure_rate_threshold: float = 0.3
    probability_threshold: float = 0.9
    min_outcomes: int = 3


class MailSettings(BaseModel):
    """The local test mail server. Mail can't leave the machine: see `local_only` and tickets/mail.py."""

    enabled: bool = True  # off for a demo on the internet, where there is no test mail server
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    pop3_host: str = "localhost"
    pop3_port: int = 1110
    pop3_user: str = "helpdesk"
    pop3_password: str = "helpdesk"
    address: str = "helpdesk@quillhaven.example"

    @field_validator("smtp_host", "pop3_host")
    @classmethod
    def local_only(cls, host: str) -> str:
        if host not in ("localhost", "127.0.0.1", "mailpit"):
            raise ValueError("mail only goes to the local test server (localhost or mailpit)")
        return host


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TIERZERO_",
        env_nested_delimiter="__",
        toml_file=ROOT / "tierzero.toml",
        extra="ignore",
    )

    database_url: str = "postgresql://tierzero:tierzero@localhost:5432/tierzero"
    data_dir: Path = ROOT / "data"
    docs_dir: Path = ROOT / "docs"
    web_dist: Path = ROOT / "web" / "dist"
    cache_dir: Path = Path.home() / ".cache" / "tierzero"
    portal_url: str = "http://localhost:8000"
    source_url: str = ""  # shown in the online demo, so that visitors find the code
    session_secret: str = "demo-only-secret-change-me"
    timezone: str = "Europe/London"
    tracing: Literal["off", "langsmith", "langfuse"] = "off"
    model: ModelSettings = Field(default_factory=ModelSettings)
    judge: ModelSettings = Field(default_factory=ModelSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    chunking: ChunkingSettings = Field(default_factory=ChunkingSettings)
    limits: LimitSettings = Field(default_factory=LimitSettings)
    shared_key: SharedKeySettings = Field(default_factory=SharedKeySettings)
    staleness: StalenessSettings = Field(default_factory=StalenessSettings)
    mail: MailSettings = Field(default_factory=MailSettings)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return init_settings, env_settings, TomlConfigSettingsSource(settings_cls)


@lru_cache
def get_settings() -> Settings:
    return Settings()
