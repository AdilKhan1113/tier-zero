"""The language side of the agent, behind one small interface.

`LLMAgentModel` works with any LangChain chat model. `BaselineAgentModel` (in baseline.py) uses no LLM at all.
Tests use scripted models. The graph can't tell them apart.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import lru_cache
from typing import Any, NamedTuple, Protocol, TypeVar

from langchain_core import exceptions as errors
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel

from tierzero.agent.context import classification_text, evidence, evidence_text, problems_text, ticket_text
from tierzero.agent.pricing import cost_usd
from tierzero.agent.prompts import load_prompt
from tierzero.agent.state import (
    AgentState,
    Block,
    BlockCheck,
    Classification,
    Draft,
    Evidence,
    Usage,
    add_usage,
)
from tierzero.agent.tools import langchain_tools
from tierzero.config import ModelSettings, Settings
from tierzero.retrieval.search import Retriever
from tierzero.safety.screen import Risk, Screening
from tierzero.safety.untrusted import fence

T = TypeVar("T", bound=BaseModel)
CACHE = {"type": "ephemeral"}
FORMAT = "Answer with one JSON object that fits this JSON schema, and nothing else:"
LOCAL_ANSWER_TOKENS = 1500  # a small model can lose the thread and never stop by itself


class ModelError(Exception):
    """The model couldn't give a usable answer. The ticket goes to a person."""


class ModelUnavailable(ModelError):
    """Nobody would get an answer now: a used-up limit, an outage, a bad key. It isn't about this ticket."""


UNAVAILABLE = (
    errors.ModelRateLimitError,
    errors.ModelAPIError,
    errors.ModelConnectionError,
    errors.ModelTimeoutError,
    errors.ModelAuthenticationError,
    errors.ModelPermissionDeniedError,
    errors.ModelNotFoundError,
    ConnectionError,
    TimeoutError,
)


def provider_error(e: Exception) -> ModelError:
    """A request that was refused for its content must stay a plain error, or a ticket could switch the model off."""
    # Google's library passes on network errors of its HTTP client, which has the same classes under two names.
    network = any(c.__name__ == "TransportError" for c in type(e).__mro__)
    kind = ModelUnavailable if network or isinstance(e, UNAVAILABLE) else ModelError
    return kind(f"{type(e).__name__} from the model provider")


class Answer[V](NamedTuple):
    value: V
    usage: Usage


class ArticleDraft(BaseModel):
    title: str
    category: str
    systems: list[str]
    audience: str
    body: str


class AgentModel(Protocol):
    @property
    def name(self) -> str: ...
    def screen(self, state: AgentState) -> Answer[Screening]: ...
    def classify(self, state: AgentState) -> Answer[Classification]: ...
    def next_step(self, state: AgentState) -> Answer[list[AnyMessage]]: ...
    def draft(self, state: AgentState) -> Answer[Draft]: ...
    def verify(self, blocks: list[Block], items: list[Evidence]) -> Answer[list[BlockCheck]]: ...
    def write_article(self, ticket: str, resolution: str) -> Answer[ArticleDraft]: ...


class _ScreenAnswer(BaseModel):
    risk: Risk
    reasons: list[str]


class _CheckAnswer(BaseModel):
    checks: list[BlockCheck]


def usage_of(message: AIMessage, model: str) -> Usage:
    meta = message.usage_metadata
    if meta is None:
        return Usage(model_calls=1)
    details = meta.get("input_token_details") or {}
    read, write = details.get("cache_read") or 0, details.get("cache_creation") or 0
    fresh = max(meta["input_tokens"] - read - write, 0)
    return Usage(
        model_calls=1,
        input_tokens=meta["input_tokens"],
        cached_tokens=read,
        output_tokens=meta["output_tokens"],
        cost_usd=cost_usd(model, fresh, read, write, meta["output_tokens"]),
    )


def blocks_text(blocks: list[Block]) -> str:
    return "\n".join(
        f"{i}. ({b.kind}) {b.text} [cites: {', '.join(b.cites) or 'none'}]" for i, b in enumerate(blocks)
    )


class LLMAgentModel:
    """`cache` turns on Anthropic's prompt caching.

    The prompt of each step is marked for caching, because it is the same for every ticket. The tool loop also
    caches the conversation so far, which would otherwise be paid for again on every turn.

    `schema_in_prompt` also writes the expected JSON format into the prompt. Local models are held to the format
    while they write, but aren't told about it. Without this, the default one rambled until the length limit.
    """

    def __init__(
        self,
        chat: BaseChatModel,
        name: str,
        *,
        prompt_version: str = "v1",
        cache: bool = False,
        schema_in_prompt: bool = False,
        callbacks: list[Any] | None = None,
    ) -> None:
        self.chat, self.name, self.version = chat, name, prompt_version
        self.cache = cache
        self.schema_in_prompt = schema_in_prompt
        self.callbacks = callbacks or []

    def _config(self, step: str) -> RunnableConfig:
        return RunnableConfig(
            callbacks=self.callbacks, run_name=f"tierzero.{step}", metadata={"prompts": self.version}
        )

    def _system(self, step: str, schema: type[BaseModel] | None = None) -> SystemMessage:
        prompt = load_prompt(self.version, step)
        if schema is not None and self.schema_in_prompt:
            prompt += f"\n\n{FORMAT}\n{json.dumps(schema.model_json_schema())}"
        if not self.cache:
            return SystemMessage(prompt)
        return SystemMessage(content=[{"type": "text", "text": prompt, "cache_control": CACHE}])

    def ask(self, step: str, schema: type[T], text: str) -> Answer[T]:
        """One structured call, repeated once if the answer doesn't fit the schema."""
        runnable = self.chat.with_structured_output(schema, method="json_schema", include_raw=True)
        messages = [self._system(step, schema), HumanMessage(text)]
        usage = Usage()
        problem = "no answer"
        for _ in range(2):
            raw, parsed, problem = self._call(lambda: runnable.invoke(messages, self._config(step)))
            if raw is not None:
                usage = add_usage(usage, usage_of(raw, self.name))
                if raw.response_metadata.get("stop_reason") == "refusal":
                    raise ModelError(f"the model declined the {step} step")
            if isinstance(parsed, schema):
                return Answer(parsed, usage)
        raise ModelError(f"the {step} step gave no usable answer ({problem})")

    @staticmethod
    def _call(call: Callable[[], Any]) -> tuple[AIMessage | None, Any, str]:
        try:
            out = call()
        except Exception as e:  # any provider error: the client has already retried what can be retried
            raise provider_error(e) from e
        return out["raw"], out["parsed"], type(out["parsing_error"]).__name__

    def screen(self, state: AgentState) -> Answer[Screening]:
        answer, usage = self.ask("screen", _ScreenAnswer, ticket_text(state))
        reasons = [] if answer.risk == "low" else answer.reasons or ["The language model finds it suspicious"]
        return Answer(Screening(risk=answer.risk, reasons=reasons), usage)

    def classify(self, state: AgentState) -> Answer[Classification]:
        return self.ask("classify", Classification, ticket_text(state))

    def next_step(self, state: AgentState) -> Answer[list[AnyMessage]]:
        """The messages to append: the opening ones on the first turn, and the model's own message, untouched."""
        opening: list[AnyMessage] = []
        if not state.get("messages"):
            text = "\n\n".join(
                [ticket_text(state), classification_text(state), evidence_text(evidence(state))]
            )
            opening = [self._system("act"), HumanMessage(text)]
        try:
            message = self.chat.bind_tools(langchain_tools()).invoke(
                [*state.get("messages", []), *opening],
                self._config("act"),
                **({"cache_control": CACHE} if self.cache else {}),
            )
        except Exception as e:
            raise provider_error(e) from e
        if not isinstance(message, AIMessage) or message.response_metadata.get("stop_reason") == "refusal":
            raise ModelError("the model declined the act step")
        return Answer([*opening, message], usage_of(message, self.name))

    def draft(self, state: AgentState) -> Answer[Draft]:
        parts = [ticket_text(state), classification_text(state), evidence_text(evidence(state))]
        done = [f"- {r['summary']}" for r in state.get("tool_results", [])]
        if done:
            parts.append("What was checked:\n" + "\n".join(done))
        parts += [describe_conflict(c) for c in state.get("conflicts", [])]
        if state.get("problems"):
            parts.append(problems_text(state))
        return self.ask("draft", Draft, "\n\n".join(parts))

    def verify(self, blocks: list[Block], items: list[Evidence]) -> Answer[list[BlockCheck]]:
        cited = {ref for b in blocks for ref in b.cites}
        text = f"{evidence_text([e for e in items if e.ref in cited])}\n\nThe drafted reply:\n{blocks_text(blocks)}"
        answer, usage = self.ask("verify", _CheckAnswer, text)
        return Answer(answer.checks, usage)

    def write_article(self, ticket: str, resolution: str) -> Answer[ArticleDraft]:
        text = f"{fence('ticket', ticket)}\n\n{fence('resolution notes', resolution)}"
        return self.ask("article", ArticleDraft, text)


def describe_conflict(conflict: dict[str, str]) -> str:
    return (
        f"{conflict['newer']} (reviewed {conflict['newer_reviewed']}) and {conflict['older']} (reviewed "
        f"{conflict['older_reviewed']}) disagree or overlap. The newer one is used, and the older one was left out."
    )


@lru_cache
def limiter(model: str, per_minute: float) -> InMemoryRateLimiter:
    """One for each model, because that is how the limits of a free key are counted."""
    return InMemoryRateLimiter(requests_per_second=per_minute / 60, max_bucket_size=1)


def build_chat(settings: ModelSettings, *, patient: bool = True) -> BaseChatModel:
    """The LangChain chat model for a `[model]` or `[judge]` section of the settings.

    `patient` is for when nothing else could answer. With a shared key the rules can, so nobody has to wait long.
    """
    timeout = 90 if patient else 30
    if settings.resolved_provider() == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=settings.anthropic_model,
            max_tokens=settings.max_tokens,
            thinking={"type": "adaptive"},
            effort=settings.effort,
            timeout=timeout,
            max_retries=3 if patient else 1,
        )
    if settings.resolved_provider() == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=settings.google_model,
            max_output_tokens=settings.max_tokens,
            timeout=timeout,
            max_retries=6 if patient else 2,  # the free models are often overloaded for a moment
            rate_limiter=limiter(settings.google_model, settings.google_requests_per_minute),
        )
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=settings.ollama_model,
        base_url=settings.ollama_url,
        temperature=0,
        num_ctx=16384,
        num_predict=min(settings.max_tokens, LOCAL_ANSWER_TOKENS),
        reasoning=False,
        client_kwargs={"timeout": 600},
    )


def build_model(settings: Settings, retriever: Retriever) -> AgentModel:
    if settings.model.resolved_provider() == "baseline":
        from tierzero.agent.baseline import BaselineAgentModel

        return BaselineAgentModel(retriever)
    from tierzero.agent.tracing import callbacks_for

    return LLMAgentModel(
        build_chat(settings.model, patient=not settings.shared_key.enabled),
        settings.model.model_name(),
        prompt_version=settings.model.prompt_version,
        cache=settings.model.resolved_provider() == "anthropic",
        schema_in_prompt=settings.model.resolved_provider() == "ollama",
        callbacks=callbacks_for(settings.tracing),
    )
