"""Prompts live in versioned folders. A new version is a new folder, and it needs a new evaluation run."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).parent


@lru_cache
def load_prompt(version: str, name: str) -> str:
    folder = FOLDER / version
    shared = (folder / "shared.md").read_text(encoding="utf-8").strip()
    return f"{shared}\n\n{(folder / f'{name}.md').read_text(encoding='utf-8').strip()}"
