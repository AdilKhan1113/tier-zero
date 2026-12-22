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
from tokenizers import Encoding, Tokenizer, Truncation

from tierzero.retrieval.models_cache import ModelFile, fetch

BATCH = 4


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


MS_MARCO = (
    "https://huggingface.co/Xenova/ms-marco-MiniLM-L-6-v2/resolve/a09144355adeed5f58c8ed011d209bf8ee5a1fec"
)

SPECS = {
    "ms-marco-MiniLM-L-6-v2": RerankerSpec(
        files=(
            ModelFile(
                "model.onnx",
                f"{MS_MARCO}/onnx/model.onnx",
                "c623d0bcb99f4622beb413eaef00cfbe5db20df9f1dd982da4b4f26022881870",
            ),
            ModelFile(
                "tokenizer.json",
                f"{MS_MARCO}/tokenizer.json",
                "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
            ),
        ),
        model_path="model.onnx",
        tokenizer_path="tokenizer.json",
    ),
}


class OnnxReranker:
    def __init__(self, name: str, cache_dir: Path, threads: int = 4) -> None:
        self._name = name
        spec = SPECS[name]
        folder = fetch(spec.files, cache_dir / "models" / name)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.enable_cpu_mem_arena = False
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
        pairs = [(query, p) for p in passages]
        encodings = self._tokenizer.encode_batch(pairs, padding=None, truncation=self._truncation)
        scores = [0.0] * len(passages)
        # Passages of similar length go together, so that little time is spent on padding.
        order = sorted(range(len(passages)), key=lambda i: len(encodings[i].ids))
        for start in range(0, len(order), BATCH):
            batch = order[start : start + BATCH]
            for i, value in zip(batch, self._run([encodings[i] for i in batch]), strict=True):
                scores[i] = value
        return scores

    def _run(self, encodings: list[Encoding]) -> list[float]:
        longest = max(len(e.ids) for e in encodings)

        def padded(rows: list[list[int]]) -> np.ndarray:
            return np.array([r + [0] * (longest - len(r)) for r in rows], dtype=np.int64)

        feed = {
            "input_ids": padded([e.ids for e in encodings]),
            "attention_mask": padded([e.attention_mask for e in encodings]),
            "token_type_ids": padded([e.type_ids for e in encodings]),
        }
        logits = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        return [float(x) for x in np.asarray(logits).reshape(len(encodings), -1)[:, 0]]


@lru_cache(maxsize=2)
def get_reranker(name: str, cache_dir: Path) -> Reranker | None:
    if name == "none":
        return None
    if name not in SPECS:
        raise ValueError(f"unknown reranker {name!r}; choose 'none' or one of {sorted(SPECS)}")
    return OnnxReranker(name, cache_dir)
