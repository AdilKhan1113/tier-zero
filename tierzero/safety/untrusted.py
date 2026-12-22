"""Everything that didn't come from our own prompts is data. It gets cleaned, labelled and fenced here.

Fencing helps a model tell data from instructions. It is not a guarantee, which is why the agent holds no tool
that could change anything.
"""

from __future__ import annotations

import re
import unicodedata

# Zero-width characters, direction overrides and "tag" characters can hide text from a person but not a model.
HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\u00ad\U000e0000-\U000e007f]")
FENCE = re.compile(r"<\s*(/?)\s*untrusted", re.IGNORECASE)
MAX_CHARS = 8000


def clean(text: str) -> tuple[str, int]:
    """(readable text, number of hidden characters that were removed)"""
    text = unicodedata.normalize("NFC", text)
    text, hidden = HIDDEN.subn("", text)
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc")
    return re.sub(r"\n{3,}", "\n\n", text).strip(), hidden


def fence(source: str, text: str) -> str:
    """Wrap data in a labelled block. The text can't close the block early."""
    text = FENCE.sub(lambda m: f"‹{m.group(1)}untrusted", text)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n[cut: too long]"
    return f'<untrusted source="{source}">\n{text}\n</untrusted>'
