"""Turns the state into the text a model reads. All of it is fenced, because none of it is an instruction."""

from __future__ import annotations

from tierzero.agent.state import AgentState, Evidence
from tierzero.safety.redact import redact
from tierzero.safety.untrusted import clean, fence

LOG_CHARS = 3000
CITABLE_TOOLS = {"directory_lookup": "DIRECTORY", "parse_diagnose_report": "DIAGNOSE"}


def evidence(state: AgentState) -> list[Evidence]:
    """Everything a reply may cite: retrieved sections, and the results of the account and Diagnose checks."""
    items = [
        Evidence(
            ref=f"{c['article_id']} §{c['section']}",
            title=f"{c['title']} (reviewed {c['last_reviewed']})",
            text=c["text"],
        )
        for c in state.get("chunks", [])
    ]
    for r in state.get("tool_results", []):
        if r["ok"] and r["tool"] in CITABLE_TOOLS:
            title = "The requester's account" if r["tool"] == "directory_lookup" else "Diagnose report"
            items.append(Evidence(ref=CITABLE_TOOLS[r["tool"]], title=title, text=r["text"]))
    return items


def ticket_text(state: AgentState) -> str:
    who = state["requester"]
    parts = [
        f"Requester: {who['employee_id']}, {who['title']}, {who['department']}, {who['location']}.",
        fence("ticket", state["text"]),
    ]
    for message in state.get("earlier", []):
        parts.append(fence(f"earlier message from {message['author']}", redact(clean(message["body"])[0])))
    for a in state.get("attachments", []):
        if a["kind"] == "diagnose":
            parts.append(f"Attachment: {a['name']} (a Diagnose report, read it with parse_diagnose_report)")
        else:
            parts.append(fence(f"attachment {a['name']}", redact(clean(a["content"])[0])[:LOG_CHARS]))
    return "\n\n".join(parts)


def classification_text(state: AgentState) -> str:
    c = state["classification"]
    return f"Classified as {c['category']}, {c['priority']}, system: {c['system']}."


def evidence_text(items: list[Evidence]) -> str:
    if not items:
        return "No evidence was found."
    return "\n\n".join(fence(e.ref, f"{e.title}\n{e.text}") for e in items)


def problems_text(state: AgentState) -> str:
    """What the checker rejected, for the second attempt."""
    lines = [f"- “{p['text']}”: {p['reason']}" for p in state.get("problems", [])]
    return "Your last draft had sentences that the evidence doesn't support. Fix or leave out:\n" + "\n".join(
        lines
    )
