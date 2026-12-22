"""Check every sentence of the draft against what it cites. Code first, then the model.

The code checks are strict and cheap: the citation must exist, and every number, address and quoted name in the
sentence must be in the cited text. The model checks what code can't: whether the source really says it.
"""

from __future__ import annotations

import re
from typing import Any

from tierzero.agent.context import evidence
from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.state import AgentState, Block, BlockCheck, Evidence, Usage

NUMBER_WORDS = {
    w: str(i)
    for i, w in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
        ]
    )
}
NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
EXACT = re.compile(r"`([^`]+)`|\b((?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?)|\*\*([^*]+)\*\*")
CLAIMS_ACTION = re.compile(
    r"\b(?:i|we)(?:'ve| have|'ll| will)? (?:now |just |already )?(?:unlock(?:ed)?|reset|changed|fixed|re-?enabled)\b"
    r"|\b(?:has|have) (?:now |just |already )?been (?:unlocked|reset)\b|\bis now (?:unlocked|active|reset)\b",
    re.IGNORECASE,
)


def _plain(text: str) -> str:
    text = text.lower().replace("’", "'").replace("*", "").replace("`", "")
    return re.sub(r"\s+", " ", text)


def _numbers(text: str) -> set[str]:
    words = {NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in NUMBER_WORDS}
    return {n.rstrip(".,:") for n in NUMBER.findall(text)} | words


def check_block(block: Block, items: dict[str, Evidence]) -> str:
    """Why this sentence can't be sent, or an empty string."""
    if CLAIMS_ACTION.search(block.text):
        return "says that a change was made"
    if block.kind == "say":
        if block.cites:
            return "a connecting sentence can't cite anything"
        if EXACT.search(block.text) or NUMBER.search(block.text):
            return "states a detail without a source"
        return ""
    if not block.cites:
        return "has no source"
    unknown = [ref for ref in block.cites if ref not in items]
    if unknown:
        return f"cites {unknown[0]}, which wasn't found for this ticket"
    source = " ".join(f"{items[ref].title} {items[ref].text}" for ref in block.cites)
    missing = _numbers(block.text) - _numbers(source)
    if missing:
        return f"the source doesn't mention {sorted(missing)[0]}"
    for match in EXACT.finditer(block.text):
        exact = next(g for g in match.groups() if g)
        if _plain(exact).rstrip(".:") not in _plain(source):
            return f"the source doesn't mention “{exact}”"
    return ""


def verify(state: AgentState, deps: Deps) -> Step:
    blocks = [Block(**b) for b in state["draft"]["blocks"]]
    items = evidence(state)
    by_ref = {e.ref: e for e in items}
    if not deps.verify or not blocks:
        return Step({"problems": []}, "Nothing to check" if deps.verify else "Verification is switched off")
    problems: dict[int, str] = {}
    for i, b in enumerate(blocks):
        if reason := check_block(b, by_ref):
            problems[i] = reason
    # No need to pay for the model's opinion on sentences that already failed.
    remaining = [i for i in range(len(blocks)) if i not in problems]
    usage = Usage()
    if remaining and any(blocks[i].kind != "say" for i in remaining):
        checks, usage = deps.model.verify([blocks[i] for i in remaining], items)
        by_index: dict[int, BlockCheck] = {c.index: c for c in checks}
        for position, i in enumerate(remaining):
            check = by_index.get(position)
            if check is None or not check.supported:
                problems[i] = check.reason if check else "the checker gave no answer for this sentence"
    found: list[dict[str, Any]] = [
        {"index": i, "text": blocks[i].text, "kind": blocks[i].kind, "reason": reason}
        for i, reason in sorted(problems.items())
    ]
    summary = f"{len(blocks) - len(found)} of {len(blocks)} sentences supported"
    return Step({"problems": found}, summary, usage, {"problems": found})
