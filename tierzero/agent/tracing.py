"""Optional tracing to LangSmith or Langfuse. Off by default, and personal data is removed before it leaves."""

from __future__ import annotations

import os
from typing import Any

from tierzero.safety.redact import redact_deep


def _anonymise(data: Any = None, **_: Any) -> Any:
    return redact_deep(data)


def callbacks_for(tracing: str) -> list[Any]:
    # LangChain starts tracing by itself when this variable is set. That path would skip the redaction.
    for variable in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        os.environ[variable] = "false"
    if tracing == "langsmith":
        from langchain_core.tracers import LangChainTracer
        from langsmith import Client

        return [LangChainTracer(client=Client(anonymizer=_anonymise))]
    if tracing == "langfuse":
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler

        Langfuse(mask=_anonymise)
        return [CallbackHandler()]
    return []
