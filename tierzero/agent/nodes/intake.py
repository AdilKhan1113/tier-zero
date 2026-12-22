from __future__ import annotations

from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.state import AgentState, Requester
from tierzero.agent.tools.diagnose import looks_like_report
from tierzero.safety.redact import redact
from tierzero.safety.untrusted import MAX_CHARS, clean


def intake(state: AgentState, deps: Deps) -> Step:
    """Clean and redact the text, look up who is asking, and label the attachments."""
    person = deps.directory.get(state["requester_id"])
    if person is None:
        raise LookupError(f"requester {state['requester_id']} isn't in the directory")
    raw = f"{state['subject']}\n{state['body']}"
    text, _ = clean(raw)
    redacted = redact(text, requester_email=person.email)[:MAX_CHARS]
    attachments = [
        {**a, "kind": "diagnose" if looks_like_report(a["content"]) else "text"}
        for a in state.get("attachments", [])
    ]
    changed = "personal data removed" if redacted != text else "no personal data found"
    names = f", {len(attachments)} attachment(s)" if attachments else ""
    return Step(
        {
            "text": redacted,
            "attachments": attachments,
            "requester": Requester(
                employee_id=person.employee_id,
                first_name=person.first_name,
                location=person.location,
                department=person.department,
                title=person.title,
            ),
        },
        f"Read the ticket: {changed}{names}",
    )
