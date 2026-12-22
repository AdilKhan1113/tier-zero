"""Sentence embeddings on the CPU through ONNX Runtime. No PyTorch, no API, no cost.

Small embedding models have short inputs, and their tokenizers cut longer text off without a word.
Here a long text is split into overlapping windows, each window is embedded, and the vectors are averaged,
so the end of a long chunk still counts.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
import onnxruntime as ort
from numpy.typing import NDArray
from tokenizers import Tokenizer

from tierzero.retrieval.models_cache import ModelFile, fetch

Vector = NDArray[np.float32]
DIMENSIONS = 384


class Embedder(Protocol):
    @property
    def name(self) -> str: ...
    def embed(self, texts: list[str]) -> Vector: ...
    def embed_query(self, text: str) -> Vector: ...


@dataclass(frozen=True)
class EmbeddingSpec:
    files: tuple[ModelFile, ...]
    model_path: str
    tokenizer_path: str
    max_tokens: int
    pooling: Literal["mean", "cls"]
    query_prefix: str = ""


SPECS = {
    "all-MiniLM-L6-v2": EmbeddingSpec(
        files=(
            ModelFile(
                "minilm",
                "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz",
                "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3",
                archive=True,
            ),
        ),
        model_path="onnx/model.onnx",
        tokenizer_path="onnx/tokenizer.json",
        max_tokens=256,
        pooling="mean",
    ),
}


BATCH = 4  # small batches keep the memory low, and on a CPU large ones aren't faster


def _normalise(v: Vector) -> Vector:
    norms = np.linalg.norm(v, axis=-1, keepdims=True)
    out: Vector = (v / np.maximum(norms, 1e-12)).astype(np.float32)
    return out


def split_windows(ids: list[int], max_tokens: int) -> list[list[int]]:
    """Cut `[CLS] ... [SEP]` into overlapping windows, each with its own [CLS] and [SEP]."""
    if len(ids) <= max_tokens:
        return [ids]
    first, body, last = ids[0], ids[1:-1], ids[-1]
    size = max_tokens - 2
    step = size - size // 8
    starts = range(0, max(len(body) - size, 0) + step, step)
    return [[first, *body[s : s + size], last] for s in starts if body[s : s + size]]


class OnnxEmbedder:
    def __init__(self, name: str, cache_dir: Path, threads: int = 2) -> None:
        self._name = name
        self.spec = SPECS[name]
        folder = fetch(self.spec.files, cache_dir / "models" / name)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        # By default the threads keep the processor busy while they wait for the next text.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        options.enable_cpu_mem_arena = False  # it would keep the peak of the first indexing for good
        self._session = ort.InferenceSession(
            str(folder / self.spec.model_path), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(folder / self.spec.tokenizer_path)).compile()

    @property
    def name(self) -> str:
        return self._name

    def embed(self, texts: list[str]) -> Vector:
        if not texts:
            return np.zeros((0, DIMENSIONS), dtype=np.float32)
        out = np.zeros((len(texts), DIMENSIONS), dtype=np.float32)
        for start in range(0, len(texts), BATCH):
            batch = texts[start : start + BATCH]
            windows: list[list[int]] = []
            owner: list[int] = []
            # Truncation is off on purpose: the file's own setting would silently cut the text.
            for i, encoding in enumerate(self._tokenizer.encode_batch(batch, padding=None, truncation=None)):
                for window in split_windows(encoding.ids, self.spec.max_tokens):
                    windows.append(window)
                    owner.append(start + i)
            for i in range(0, len(windows), BATCH):
                np.add.at(out, owner[i : i + BATCH], self._run(windows[i : i + BATCH]))
        return _normalise(out)

    def _run(self, windows: list[list[int]]) -> Vector:
        longest = max(len(w) for w in windows)
        ids = np.array([w + [0] * (longest - len(w)) for w in windows], dtype=np.int64)
        mask = np.array([[1] * len(w) + [0] * (longest - len(w)) for w in windows], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        if self.spec.pooling == "cls":
            return _normalise(hidden[:, 0])
        weights = mask[..., None].astype(np.float32)
        return _normalise((hidden * weights).sum(1) / np.maximum(weights.sum(1), 1e-9))

    def embed_query(self, text: str) -> Vector:
        vector: Vector = self.embed([self.spec.query_prefix + text])[0]
        return vector


STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "can",
        "do",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "my",
        "no",
        "not",
        "of",
        "on",
        "or",
        "so",
        "that",
        "the",
        "this",
        "to",
        "up",
        "was",
        "we",
        "what",
        "when",
        "which",
        "will",
        "with",
        "you",
        "your",
    ]
)


class HashEmbedder:
    """Word hashing instead of a neural network. For tests only: instant, offline and deterministic."""

    name = "hash-test-embedder"

    def embed(self, texts: list[str]) -> Vector:
        out = np.zeros((len(texts), DIMENSIONS), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                if word not in STOPWORDS:
                    stem = word[:6]
                    digest = hashlib.md5(stem.encode(), usedforsecurity=False).digest()
                    out[row, int.from_bytes(digest[:4], "big") % DIMENSIONS] += 1.0
        return _normalise(np.sqrt(out))

    def embed_query(self, text: str) -> Vector:
        vector: Vector = self.embed([text])[0]
        return vector


@lru_cache(maxsize=4)
def get_embedder(name: str, cache_dir: Path) -> Embedder:
    if name == HashEmbedder.name:
        return HashEmbedder()
    if name not in SPECS:
        raise ValueError(f"unknown embedding model {name!r}; choose one of {sorted(SPECS)}")
    return OnnxEmbedder(name, cache_dir)
