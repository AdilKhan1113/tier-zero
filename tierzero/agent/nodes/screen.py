from __future__ import annotations

from tierzero.agent.nodes.common import Deps, Step
from tierzero.agent.state import AgentState
from tierzero.safety.screen import Screening, combine, screen_text
from tierzero.safety.untrusted import clean


def screen(state: AgentState, deps: Deps) -> Step:
    """Rules first, then the model's opinion. Either one can raise the risk, neither can lower it."""
    raw = f"{state['subject']}\n{state['body']}"
    text, hidden = clean(raw)
    others = [p for p in deps.directory.mentioned_in(text) if p.employee_id != state["requester_id"]]
    findings = screen_text(text, source="ticket", mentioned=others, hidden_characters=hidden)
    for a in state.get("attachments", []):
        content, hidden = clean(a["content"])
        findings += screen_text(content, source=f"attachment {a['name']}", hidden_characters=hidden)
    result = combine(findings).merge(Screening(**state.get("screened_before", {})))
    answer = deps.model.screen(state) if result.risk != "high" else None
    if answer:
        result = result.merge(answer.value)
    summary = f"Manipulation risk: {result.risk}" + (
        f" ({'; '.join(result.reasons)})" if result.reasons else ""
    )
    return Step(
        {"screening": result.model_dump()}, summary, answer.usage if answer else {}, result.model_dump()
    )
