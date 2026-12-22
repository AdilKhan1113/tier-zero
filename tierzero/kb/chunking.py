"""Split articles into chunks: by heading first, then by size, never in the middle of a step.

An article becomes sections (one per heading). A section becomes blocks: paragraphs, tables and lists.
Blocks are packed up to the target size. A numbered procedure is one block, so it's only split when it is
bigger than a whole chunk, and then only between steps.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tierzero.config import ChunkingSettings
from tierzero.kb.models import Article, Chunk

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
STEP = re.compile(r"^\d+[.)]\s")
LIST_ITEM = re.compile(r"^([-*+]|\d+[.)])\s")
TOKEN = re.compile(r"\w+|[^\w\s]")


def count_tokens(text: str) -> int:
    """Words and punctuation marks. Within about 15% of BERT's count, and needs no model to be loaded."""
    return len(TOKEN.findall(text))


@dataclass
class Block:
    lines: list[str]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def is_steps(self) -> bool:
        return bool(STEP.match(self.lines[0]))


@dataclass
class Section:
    path: list[str]
    blocks: list[Block] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks)


def split_sections(body: str) -> list[Section]:
    sections = [Section([])]
    path: list[tuple[int, str]] = []
    paragraph: list[str] = []
    fenced = False

    def flush() -> None:
        if paragraph:
            sections[-1].blocks.append(Block(paragraph.copy()))
            paragraph.clear()

    for line in body.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        heading = None if fenced else HEADING.match(line)
        if heading:
            flush()
            level = len(heading.group(1))
            path = [p for p in path if p[0] < level] + [(level, heading.group(2))]
            sections.append(Section([title for _, title in path]))
        elif not line.strip() and not fenced:
            flush()
        elif paragraph and STEP.match(line) and not LIST_ITEM.match(paragraph[0]):
            flush()  # "Do this:" directly followed by "1. ..." starts a new block
            paragraph.append(line)
        else:
            paragraph.append(line)
    flush()
    return [s for s in sections if s.blocks]


def _split_steps(block: Block, limit: int) -> list[Block]:
    """Break an over-long list between items. Continuation lines stay with their item."""
    items: list[list[str]] = []
    for line in block.lines:
        if LIST_ITEM.match(line) or not items:
            items.append([line])
        else:
            items[-1].append(line)
    out: list[Block] = []
    current: list[str] = []
    for item in items:
        if current and count_tokens("\n".join(current + item)) > limit:
            out.append(Block(current))
            current = []
        current = current + item
    out.append(Block(current))
    return out


def _pack(section: Section, cfg: ChunkingSettings) -> list[Section]:
    """Split one section by size, carrying a small overlap of prose into the next piece."""
    if count_tokens(section.text) <= cfg.target_tokens:
        return [section]
    blocks: list[Block] = []
    for b in section.blocks:
        too_big = count_tokens(b.text) > cfg.target_tokens
        blocks += _split_steps(b, cfg.target_tokens) if too_big else [b]
    pieces = [Section(section.path)]
    for b in blocks:
        current = pieces[-1]
        if current.blocks and count_tokens(current.text) + count_tokens(b.text) > cfg.target_tokens:
            last = current.blocks[-1]
            carry = not last.is_steps and count_tokens(last.text) <= cfg.overlap_tokens
            pieces.append(Section(section.path, [last] if carry else []))
        pieces[-1].blocks.append(b)
    return pieces


def _render(section: Section) -> str:
    """The section's own heading stays in the text, so a merged chunk still reads as an article."""
    return (f"## {section.path[-1]}\n\n" if section.path else "") + section.text


def chunk_article(article: Article, cfg: ChunkingSettings) -> list[Chunk]:
    pieces = [p for s in split_sections(article.body) for p in _pack(s, cfg)]
    # Merge a very small piece into the one before it: a two-line section retrieves badly on its own.
    merged: list[tuple[list[str], str]] = []
    for piece in pieces:
        text = _render(piece)
        if merged:
            path, previous = merged[-1]
            small = min(count_tokens(previous), count_tokens(text)) < cfg.min_tokens
            if small and count_tokens(previous) + count_tokens(text) <= cfg.target_tokens:
                merged[-1] = (path or piece.path, f"{previous}\n\n{text}")
                continue
        merged.append((piece.path, text))
    return [
        Chunk(article_id=article.id, section=i, heading_path=path, text=text)
        for i, (path, text) in enumerate(merged, 1)
    ]


def embedding_text(article: Article, chunk: Chunk) -> str:
    """What gets embedded and indexed for keywords: the chunk plus the context a reader would have."""
    path = " > ".join(chunk.heading_path)
    return f"{article.title}\n{path}\n{', '.join(article.systems)}\n\n{chunk.text}"
