"""Optional cross-encoder reranking.

A bi-encoder embeds the question and the chunk separately. A cross-encoder reads them together, which is
slower and usually more precise, so it only sees the top 20 candidates.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort
from tokenizers import Padding, Tokenizer, Truncation

from tierzero.retrieval.models_cache import ModelFile, fetch


class Reranker(Protocol):
    @property
    def name(self) -> str: ...
    def score(self, query: str, passages: list[str]) -> list[float]: ...


@dataclass(frozen=True)
class RerankerSpec:
    files: tuple[ModelFile, ...]
    model_path: str
    tokenizer_path: str
    max_tokens: int = 512


SPECS: dict[str, RerankerSpec] = {}


class OnnxReranker:
    def __init__(self, name: str, cache_dir: Path, threads: int = 4) -> None:
        self._name = name
        spec = SPECS[name]
        folder = fetch(spec.files, cache_dir / "models" / name)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        self._session = ort.InferenceSession(
            str(folder / spec.model_path), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(folder / spec.tokenizer_path)).compile()
        self._truncation = Truncation(spec.max_tokens, strategy="only_second")

    @property
    def name(self) -> str:
        return self._name

    def score(self, query: str, passages: list[str]) -> list[float]:
        encodings = self._tokenizer.encode_batch(
            [(query, p) for p in passages], padding=Padding(), truncation=self._truncation
        )
        feed = {
            "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in encodings], dtype=np.int64),
        }
        logits = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        return [float(x) for x in np.asarray(logits).reshape(len(passages), -1)[:, 0]]


@lru_cache(maxsize=2)
def get_reranker(name: str, cache_dir: Path) -> Reranker | None:
    if name == "none":
        return None
    if name not in SPECS:
        raise ValueError(f"unknown reranker {name!r}; choose 'none' or one of {sorted(SPECS)}")
    return OnnxReranker(name, cache_dir)
