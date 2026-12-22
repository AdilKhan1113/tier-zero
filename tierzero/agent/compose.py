"""The parts of a reply that code writes: greeting, numbering, what happens next, and what was done.

The model never says that an account was changed. That sentence is written here, from the database record.
"""

from __future__ import annotations

import re
from typing import Any

from tierzero.agent.context import evidence
from tierzero.agent.state import AgentState, Block
from tierzero.tickets.sla import TARGETS

SIGN_OFF = "Tier Zero, the automated assistant of Quillhaven IT"
IDENTITY_REQUEST = (
    "I found the likely cause, and putting it right needs a change to your account. To confirm that it's you, "
    "open this ticket in the portal and type the six-digit code that was just sent to your registered phone. "
    "Nothing changes until a technician has approved it."
)
REFUSAL = (
    "I can't help with this request. Access or changes to an account can only be requested by the person it "
    "belongs to, after an identity check. If that's you, please raise the ticket from your own account. "
    "A person on our Security team will look at this ticket."
)
DONE = {
    "unlock": "Your account has been unlocked. A technician approved it.",
    "password_reset": "Your password has been reset. A technician approved it. You'll be asked to choose a new "
    "password the next time you sign in.",
}


def cite(refs: list[str]) -> str:
    """Only article sections are shown as sources. "We looked at your account" needs no footnote."""
    shown = [r for r in refs if r.startswith("KB-")]
    return "".join(f" [{r}]" for r in shown)


def plain(text: str) -> str:
    """Replies are plain text, also in emails, so bold and code marks copied from an article would only be noise."""
    return re.sub(r"\*\*(.+?)\*\*|`([^`]+)`", lambda m: m.group(1) or m.group(2), text.strip())


def render(blocks: list[Block]) -> str:
    """Steps become a numbered list, questions a bulleted one, everything else sentences in paragraphs."""
    parts: list[str] = []
    previous, number = "", 0
    for b in blocks:
        text = plain(b.text)
        if b.kind == "step":
            number = number + 1 if previous == "step" else 1
            line, joiner = f"{number}. {text}{cite(b.cites)}", "\n" if previous == "step" else "\n\n"
            previous = "step"
        elif b.kind == "say" and text.endswith("?"):
            line, joiner = f"- {text}", "\n" if previous == "question" else "\n\n"
            previous = "question"
        else:
            line, joiner = f"{text}{cite(b.cites)}", " " if previous == "text" else "\n\n"
            previous = "text"
        parts.append((joiner if parts else "") + line)
    return "".join(parts)


def letter(state: AgentState, *paragraphs: str) -> str:
    greeting = f"Hi {state['requester']['first_name']},"
    return "\n\n".join([greeting, *(p for p in paragraphs if p), SIGN_OFF])


def handed_over(state: AgentState, queue: str) -> str:
    priority = state.get("classification", {}).get("priority", "P3")
    return (
        f"I've passed your ticket to a person on our {queue} team, together with everything you told me. "
        f"They'll answer {TARGETS[priority].promise}."
    )


def handover(state: AgentState, reason: str) -> dict[str, Any]:
    """The summary a technician reads first. What was checked comes from the trace, not from the model."""
    draft = state.get("draft", {})
    articles = {c["article_id"]: c for c in state.get("chunks", [])}
    checked = [r["summary"] for r in state.get("tool_results", [])]
    if state.get("chunks"):
        checked.insert(0, f"Searched the knowledge base (best match {state.get('confidence', 0.0):.2f})")
    return {
        "reason": reason,
        "symptoms": draft.get("symptoms") or state["subject"],
        "checked": checked,
        "ruled_out": draft.get("ruled_out", []),
        "next_step": draft.get("next_step") or "Read the ticket and contact the employee.",
        "articles": [
            {"id": a, "title": c["title"], "last_reviewed": c["last_reviewed"]} for a, c in articles.items()
        ],
        "conflicts": state.get("conflicts", []),
        "risk_reasons": state.get("screening", {}).get("reasons", []),
    }


def sources(state: AgentState, blocks: list[Block]) -> list[dict[str, str]]:
    """The cited sections, for the UI's links and the list at the end of an email."""
    titles = {e.ref: e.title for e in evidence(state)}
    refs = dict.fromkeys(r for b in blocks for r in b.cites if r.startswith("KB-"))
    return [{"ref": r, "title": titles.get(r, "")} for r in refs]
