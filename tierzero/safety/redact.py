"""Take personal data and secrets out of text before it reaches a model, a log or a trace.

Rules, not a model: they are predictable and testable, and they will miss things. SAFETY.md says so.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SECRET = re.compile(
    r"(?i)\b(pass(?:word|code|phrase)|pwd|pin|one-time code|recovery key|token|api key|secret)"
    r"([ \t]*(?:is|was|=|:)[ \t]*)[\"'“‘]?(?!\[)([^\s\"'”’,;]{4,})"
)
BITLOCKER_KEY = re.compile(r"\b(?:\d{6}-){7}\d{6}\b")
CARD = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
PHONE = re.compile(r"(?<![\w-])(?:\+\d{1,3}[ -]?)?(?:\(?\d{2,5}\)?[ -]?)\d{3,4}[ -]?\d{3,4}(?![\w-])")
IP_ADDRESS = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# "my password is not working" is a symptom, not a secret.
NOT_SECRETS = frozenset(
    [
        "wrong",
        "incorrect",
        "correct",
        "right",
        "expired",
        "expiring",
        "invalid",
        "locked",
        "refused",
        "rejected",
        "working",
        "blocked",
        "changed",
        "reset",
        "gone",
        "forgotten",
        "needed",
        "required",
        "being",
        "about",
        "from",
        "that",
        "never",
        "still",
        "always",
        "also",
        "just",
        "only",
        "fine",
        "accepted",
        "weak",
        "short",
        "same",
        "different",
        "ignored",
        "asked",
        "shown",
        "saved",
        "stored",
        "unknown",
        "what",
        "when",
    ]
)


def _secret(match: re.Match[str]) -> str:
    if match.group(3).lower().strip(".!?") in NOT_SECRETS:
        return match.group(0)
    return f"{match.group(1)}{match.group(2)}[secret]"


def redact(text: str, *, requester_email: str = "", names: Iterable[str] = ()) -> str:
    """`names` are replaced too when given. Logs and traces pass them, the agent's own input doesn't."""

    def email(match: re.Match[str]) -> str:
        address = match.group(0).lower()
        if address == requester_email.lower():
            return "[requester's email]"
        if address.startswith("helpdesk@"):
            return match.group(0)
        return "[staff email]" if address.endswith("@quillhaven.example") else "[outside email]"

    text = BITLOCKER_KEY.sub("[recovery key]", text)
    text = SECRET.sub(_secret, text)
    text = EMAIL.sub(email, text)
    text = CARD.sub("[card number]", text)
    text = PHONE.sub("[phone]", text)
    for name in names:
        text = re.sub(re.escape(name), "[person]", text, flags=re.IGNORECASE)
    return text


def redact_deep(value: object, names: Iterable[str] = ()) -> object:
    """Redact every string inside nested dicts and lists. Used for exported traces."""
    names = list(names)
    if isinstance(value, str):
        return IP_ADDRESS.sub("[ip]", redact(value, names=names))
    if isinstance(value, dict):
        return {k: redact_deep(v, names) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact_deep(v, names) for v in value]
    return value
