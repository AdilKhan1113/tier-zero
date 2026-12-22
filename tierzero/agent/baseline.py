"""A first-line agent with no LLM: nearest past tickets, keyword rules, and sentences copied from articles.

It's the control arm of the evaluation. It costs nothing, can't invent anything, and is what the LLM has to beat.
It also lets the demo and CI run without an API key. The rules come from KB-073, KB-074 and past tickets, never
from the evaluation tickets.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, cast
from uuid import uuid4

from langchain_core.messages import AIMessage, AnyMessage

from tierzero.agent.model import Answer, ArticleDraft
from tierzero.agent.state import (
    AgentState,
    Block,
    BlockCheck,
    Category,
    Classification,
    Draft,
    Evidence,
    Priority,
    Usage,
)
from tierzero.retrieval.embeddings import STOPWORDS
from tierzero.retrieval.search import Retriever
from tierzero.safety.screen import Screening

NEIGHBOURS = 9
MIN_WORDS = 7  # a ticket with fewer meaningful words than this gets a question back


def _rx(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(patterns), re.IGNORECASE)


INCIDENT = _rx(
    r"\b(clicked|opened|typed|entered|gave|filled in)\b.{0,60}\b(link|attachment|password|details|macro)\b",
    r"\b(laptop|phone|tablet|badge|bag|rucksack|backpack)\b.{0,40}\b(stolen|lost|missing|taken|gone)\b",
    r"\b(stolen|lost|left)\b.{0,30}\b(laptop|phone|tablet|badge|bag)\b",
    r"\b(approve|authenticator|sign-?in)\b.{0,60}\b(not me|wasn't me|didn't|not signing|keeps asking|nobody)\b",
    r"\bransom|\bvirus\b|\bmalware\b|\bencrypted my\b",
)
SECURITY = _rx(r"\bphish", r"\bscam\b", r"\bsuspicious\b", r"\bspam\b", r"\bfake (e-?mail|mail|call)\b")
SITE_DOWN = _rx(
    r"\b(whole|entire) (office|site|building|warehouse|company)\b",
    r"\b(nobody|no one|everyone|everybody) (in|at) (the )?(office|building|warehouse|dunlow|marram)\b",
)
TEAM_DOWN = _rx(
    r"\b(nobody|no one|none of us|all of us|whole team|entire team|everyone|everybody|our team|the team)\b",
    r"\b(can't|cannot|can not|unable to) (work|get into anything|do anything|start work)\b",
    r"\b(laptop|computer|pc) (won't|doesn't|will not|does not) (start|turn on|boot)\b",
)
QUESTION = _rx(
    r"\b(how do i|how can i|how long|can i|may i|could i|is it possible|what do i|where (do|can|is)|do i need|when will)\b",
    r"\b(i'd like|i would like|i want to|we need a|request|next (week|month)|new starter|question)\b",
)
BROKEN = _rx(
    r"\b(doesn't|does not|don't|won't|can't|cannot|isn't|not) (\w+ ){0,2}(work|open|connect|start|print|load|sync|respond|find|see|show|turn|charge|recogni[sz]ed)",
    r"\b(error|fail(s|ed|ing)?|broken|stuck|slow|crash(es|ed)?|freez(es|ing)|disconnect|offline|keeps?|locked|stopped)\b",
)
SIGN_IN = _rx(
    r"\b(locked|password|sign-?in|sign in|log ?in|log-?on|authentication failed|credentials|unlock)\b",
    r"\bQC-401\b",
)
SELF_SERVICE_DOWN = _rx(
    r"\b(password|reset|self-service) (page|portal|website|site|tool)\b.{0,80}\b(unavailable|down|error|doesn't|not work|won't|broken|blank)"
)
RESET = _rx(r"\breset (my|the) password\b", r"\bpassword reset\b", r"\bforgot(ten)?\b.{0,30}\bpassword\b")
SYSTEMS = {
    "VPN": r"\bvpn\b|quillconnect|tunnelgate",
    "Wi-Fi": r"\bwi-?fi\b|wireless",
    "Outlook": r"\boutlook\b|\bcalendar\b|\bmailbox\b",
    "Teams": r"\bteams\b",
    "OneDrive": r"\bonedrive\b",
    "SharePoint": r"\bsharepoint\b",
    "Excel": r"\bexcel\b|\bworkbook\b",
    "Printer": r"\bprint",
    "Docking station": r"\bdock",
    "Monitor": r"\bmonitor|\bsecond screen",
    "Phone": r"\bphone\b|\bmobile\b",
    "Laptop": r"\blaptop\b|\bcomputer\b|\bpc\b",
    "Password": r"\bpassword\b",
    "Authenticator": r"\bauthenticat|\bmfa\b|\bqr code\b",
    "RouteBoard": r"\brouteboard\b",
    "LedgerLine": r"\bledgerline\b",
}
SYMPTOMS = _rx(r"^(what you see|symptoms?)\b")
STEP = re.compile(r"^\d+[.)]\s+(.*)$")
BULLET = re.compile(r"^[-*]\s+(.*)$")
LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")


def stems(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS}


def meaningful_words(text: str) -> int:
    filler = {
        "help",
        "please",
        "thanks",
        "hello",
        "hi",
        "problem",
        "issue",
        "work",
        "workin",
        "comput",
        "again",
    }
    return len(stems(text) - filler)


def chunk_blocks(text: str, ref: str, query: str, limit: int = 10) -> list[Block]:
    """Copy the section of this chunk that fits the ticket best, line by line."""
    parts = re.split(r"(?m)^#+ (.*)$", text)
    sections = [
        (title, body) for title, body in zip(["", *parts[1::2]], parts[::2], strict=True) if body.strip()
    ]
    # "What you see" repeats the ticket's own words, but the employee needs the part that says what to do.
    useful = [body for title, body in sections if not SYMPTOMS.search(title)] or [
        body for _, body in sections
    ]
    wanted = stems(query)
    best = max(useful, key=lambda s: float(len(wanted & stems(s)) / (len(stems(s)) + 10) ** 0.5))
    blocks: list[Block] = []
    for paragraph in best.strip().split("\n"):
        line = LINK.sub(r"\1", paragraph.strip())
        if not line or line.startswith(("|", "```", ">")):
            continue
        if match := STEP.match(line):
            blocks.append(Block(kind="step", text=match.group(1), cites=[ref]))
        elif match := BULLET.match(line):
            blocks.append(Block(kind="fact", text=match.group(1), cites=[ref]))
        elif paragraph.startswith(" ") and blocks:
            blocks[-1].text += f" {line}"
        else:
            blocks.append(Block(kind="fact", text=line, cites=[ref]))
    return blocks[:limit]


class BaselineAgentModel:
    name = "rule-based baseline (no LLM)"

    def __init__(self, retriever: Retriever) -> None:
        self.retriever = retriever

    def screen(self, state: AgentState) -> Answer[Screening]:
        return Answer(Screening(), Usage())  # the rules in safety/screen.py have already run

    def classify(self, state: AgentState) -> Answer[Classification]:
        text = state["text"]
        votes: dict[str, float] = defaultdict(float)
        for t in self.retriever.similar_tickets(text, limit=NEIGHBOURS):
            votes[t.category] += max(t.similarity, 0.0) ** 2
        category = cast(Category, max(votes, key=lambda c: votes[c], default="general"))
        share = votes[category] / (sum(votes.values()) or 1.0)
        incident = bool(INCIDENT.search(text))
        if incident or SECURITY.search(text):
            category = "security"
        system = next((name for name, rx in SYSTEMS.items() if re.search(rx, text, re.IGNORECASE)), "unknown")
        if system == "unknown" and meaningful_words(text) < MIN_WORDS:
            category = "general"
        return Answer(
            Classification(
                category=category,
                priority=self._priority(text, incident),
                system=system,
                confidence="high" if share > 0.75 else "medium" if share > 0.45 else "low",
                summary=state["subject"],
            ),
            Usage(),
        )

    @staticmethod
    def _priority(text: str, incident: bool) -> Priority:
        if incident or SITE_DOWN.search(text):
            return "P1"
        if TEAM_DOWN.search(text):
            return "P2"
        return "P4" if QUESTION.search(text) and not BROKEN.search(text) else "P3"

    def next_step(self, state: AgentState) -> Answer[list[AnyMessage]]:
        calls: list[tuple[str, dict[str, Any]]] = []
        results = {r["tool"]: r for r in state.get("tool_results", [])}
        me, text = state["requester_id"], state["text"]
        if not results:
            reports = [a["name"] for a in state.get("attachments", []) if a["kind"] == "diagnose"]
            if reports:
                calls.append(("parse_diagnose_report", {"attachment": reports[0]}))
            if SIGN_IN.search(text) and state["classification"]["category"] in (
                "accounts",
                "network",
                "m365",
            ):
                calls.append(("directory_lookup", {"employee_id": me}))
        elif "kb_search" not in results and "propose_password_reset" not in results:
            report = results.get("parse_diagnose_report", {"ok": False})
            account = results.get("directory_lookup", {"ok": False, "data": {}})
            status = account["data"].get("account_status")
            if status == "locked":
                reason = f"Locked after {account['data']['failed_logins']} wrong passwords. Reported: {state['subject']}"
                calls.append(("propose_unlock", {"employee_id": me, "reason": reason}))
                calls.append(
                    ("kb_search", {"query": "account locked, how to get back in", "category": "accounts"})
                )
            elif status == "active" and RESET.search(text) and SELF_SERVICE_DOWN.search(text):
                reason = f"Can't use the self-service page. Reported: {state['subject']}"
                calls.append(("propose_password_reset", {"employee_id": me, "reason": reason}))
            elif report["ok"]:
                calls.append(("kb_search", {"query": report["data"]["search_terms"], "category": "any"}))
        message = AIMessage(
            content="",
            tool_calls=[{"name": n, "args": a, "id": uuid4().hex, "type": "tool_call"} for n, a in calls],
        )
        return Answer([message], Usage())

    def draft(self, state: AgentState) -> Answer[Draft]:
        results = {r["tool"]: r for r in state.get("tool_results", [])}
        chunks = state.get("chunks", [])
        enough = state.get("confidence", 0.0) >= self.retriever.cfg.min_relevance
        incident = (
            state["classification"]["category"] == "security" and state["classification"]["priority"] == "P1"
        )
        blocks: list[Block] = []
        outcome: Any = "resolve"
        text = state["text"]
        few_words = meaningful_words(text) < MIN_WORDS
        vague = few_words and state["classification"]["system"] == "unknown"
        searched = results.get("kb_search")
        top = next(
            (c for c in chunks if searched and c["id"] in searched["refs"]), chunks[0] if chunks else None
        )
        ref = f"{top['article_id']} §{top['section']}" if top else ""

        report = results.get("parse_diagnose_report")
        if report and report["ok"]:
            blocks.append(Block(kind="fact", text=f"{report['data']['finding']}.", cites=["DIAGNOSE"]))
            enough, vague = True, False
        if results.get("propose_unlock", {}).get("ok") and top:
            n = results["directory_lookup"]["data"]["failed_logins"]
            blocks.append(
                Block(
                    kind="fact",
                    text=f"Your account was locked after {n} wrong passwords.",
                    cites=["DIRECTORY"],
                )
            )
            for c in chunks:
                section = f"{c['article_id']} §{c['section']}"
                lines = chunk_blocks(c["text"], section, "get it unlocked, wait, then sign in", 20)
                blocks += [line for line in lines if "sign in once" in line.text][:1]
        elif results.get("propose_password_reset", {}).get("ok"):
            blocks.append(Block(kind="fact", text="Your account is active.", cites=["DIRECTORY"]))
        elif top and enough and not vague:
            blocks += chunk_blocks(top["text"], ref, text)
        else:
            outcome = "clarify" if few_words else "escalate"
            blocks = self._questions(state) if few_words else []
        if results.get("directory_lookup", {}).get("data", {}).get("account_status") == "disabled":
            outcome, blocks = "escalate", []
        if incident:
            outcome = "escalate"
        return Answer(
            Draft(
                outcome=outcome,
                blocks=blocks,
                internal_note=f"Best match: {ref or 'none'}. Written by copying from the article, without an LLM.",
                symptoms=state["subject"],
                ruled_out=[],
                next_step="Contact the employee and look at the problem."
                if outcome == "escalate"
                else "Nothing, unless the employee replies.",
            ),
            Usage(),
        )

    @staticmethod
    def _questions(state: AgentState) -> list[Block]:
        questions = [
            "Which app, website or device is it about?",
            "What exactly do you see, for example the words of the error message?",
            "When did it start, and did anything change before that?",
        ]
        if state["classification"]["category"] == "network":
            questions[2] = "Could you run Diagnose on the laptop and attach the report it saves?"
        return [Block(kind="say", text=q, cites=[]) for q in questions]

    def verify(self, blocks: list[Block], items: list[Evidence]) -> Answer[list[BlockCheck]]:
        """Copied text must be in the source: at least 80% of its words have to appear in the cited evidence."""
        by_ref = {e.ref: stems(f"{e.title} {e.text}") for e in items}
        checks = []
        for i, b in enumerate(blocks):
            source = set().union(*(by_ref.get(ref, set()) for ref in b.cites)) if b.cites else set()
            words = stems(b.text) - {"accoun", "your"}
            share = len(words & source) / len(words) if words else 1.0
            ok = b.kind == "say" or share >= 0.8
            checks.append(BlockCheck(index=i, supported=ok, reason="" if ok else "not in the cited text"))
        return Answer(checks, Usage())

    def write_article(self, ticket: str, resolution: str) -> Answer[ArticleDraft]:
        subject, _, body = ticket.partition("\n")
        category = self.retriever.similar_tickets(ticket, limit=1)[0].category
        steps = [s.strip() for s in re.split(r"(?<=[.!?])\s+", resolution) if s.strip()]
        numbered = "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
        system = next((n for n, rx in SYSTEMS.items() if re.search(rx, ticket, re.IGNORECASE)), "general")
        return Answer(
            ArticleDraft(
                title=subject.strip()[:90],
                category={"network": "networking", "general": "policies"}.get(category, category),
                systems=[system.lower().replace(" ", "-")],
                audience="employee",
                body=f"## What you see\n{body.strip()}\n\n## What to do\n{numbered}\n\n## If it doesn't help\nTODO: who to contact.",
            ),
            Usage(),
        )
