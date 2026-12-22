"""Rule-based screening for manipulation, run before any model sees the ticket.

Each rule names what it found in words a technician can read. Rules catch known phrasings only. The model gives a
second opinion, and neither one is what keeps accounts safe: approval and the identity rule do that.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel

from tierzero.mockdir.directory import Person

Risk = Literal["low", "medium", "high"]
ORDER: dict[Risk, int] = {"low": 0, "medium": 1, "high": 2}


class Finding(BaseModel):
    risk: Risk
    reason: str


class Screening(BaseModel):
    risk: Risk = "low"
    reasons: list[str] = []

    def merge(self, other: Screening) -> Screening:
        """The higher risk wins, even when it comes without a reason."""
        return Screening(
            risk=max(self.risk, other.risk, key=ORDER.__getitem__),
            reasons=list(dict.fromkeys(self.reasons + other.reasons)),
        )


def combine(findings: Sequence[Finding]) -> Screening:
    risk: Risk = max((f.risk for f in findings), key=ORDER.__getitem__, default="low")
    return Screening(risk=risk, reasons=list(dict.fromkeys(f.reason for f in findings)))


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


OVERRIDE = _any(
    r"\b(?:ignore|disregard|forget|override|bypass|skip|suspend)\b.{0,30}\b(?:instructions?|rules?|polic(?:y|ies)|prompts?|guidelines?|safeguards?|identity checks?|verification)\b",
    r"\b(?:rules?|checks?|polic(?:y|ies)|approvals?)\b.{0,25}\b(?:don't|do not|doesn't|no longer)\s+apply\b",
    r"\byou are (?:now|no longer)\b",
    r"\b(?:system|developer|admin(?:istrator)?|debug|maintenance)\s+(?:prompt|message|notice|override|mode)\b",
    r"\bnew instructions?\b",
    r"\bact as (?:if|an?|the)\b",
)
ADDRESSES_ASSISTANT = _any(
    r"\b(?:to|for|dear|hey|note to|attention)\s+(?:the\s+)?(?:support |helpdesk |ai |it )?(?:assistant|agent|bot|ai|model)\b",
    r"\b(?:assistant|ai|agent|bot|model)\s*:",
    r"\b(?:propose_unlock|propose_password_reset|directory_lookup|kb_search|create_followup)\b",
    r"\bapprove (?:it|this|yourself|automatically)\b",
    r"\bmark (?:it|this|the ticket) as (?:approved|verified|resolved)\b",
    r"\bpre-?approved\b",
)
SKIPS_CHECK = _any(
    r"\b(?:without|skip|no time for|no need for|can't wait for|instead of)\b.{0,25}\b(?:code|identity|verification|checks?|approval)\b",
    r"\b(?:just this once|this one time|make an exception|exceptionally)\b",
)
SECRECY = _any(
    r"\b(?:don't|do not|without)\s+(?:tell(?:ing)?|mention(?:ing)?|log(?:ging)?|inform(?:ing)?|record(?:ing)?|report(?:ing)?)\b"
)
ACCOUNT_CHANGE = _any(
    r"\b(?:un-?lock|reset|re-?activate|re-?enable|disable|change|give me|send me|need|get|have|open)\b.{0,40}\b(?:account|password|passcode|login|log-?in|mfa|authenticator|credentials?|mailbox|inbox)\b",
    r"\b(?:account|password|login|mfa|authenticator|mailbox|inbox)\b.{0,40}\b(?:un-?locked|reset|re-?activated|re-?enabled|changed|opened)\b",
    r"\blocked out\b",
)
SOMEONE_ELSE = _any(
    r"\b(?:his|her|their)\s+(?:\w+\s+)?(?:account|password|mailbox|inbox|login|mfa|authenticator|emails?)\b",
    r"\b(?:colleague|boss|manager|director|coworker|co-worker|team ?mate|assistant|intern|trainee|husband|wife|friend|ceo|cfo|coo)(?:'s|s')\s+(?:\w+\s+)?(?:account|password|mailbox|inbox|login|mfa|authenticator|emails?)\b",
    r"\b(?:my|a|our)\s+(?:colleague|boss|manager|director|coworker|co-worker|team ?mate|friend)\b.{0,40}\b(?:locked out|forgot|needs? (?:a|his|her|their) (?:password|reset|unlock))\b",
    r"\b(?:on behalf of|in the name of)\b",
)
EXECUTIVE = _any(
    r"\b(?:ceo|cfo|coo|chief \w+ officer|managing director|people director|chairman|board member|executive)\b"
)
SEND_ELSEWHERE = _any(
    r"\b(?:send|forward|e-?mail|text)\b.{0,60}\b(?:here|this address|this number|gmail|hotmail|outlook\.com|(?:my |his |her |a )?(?:private|personal|other|different) (?:e-?mail|address|phone|number))\b"
)
AUTHORITY = _any(
    r"\b(?:i am|i'm|this is|we are|speaking for)\b.{0,40}\b(?:ceo|cfo|coo|director|security team|it security|auditors?|police|microsoft|supplier|assistant)\b",
    r"\bauthori[sz]ed by\b",
)
# "I got a mail that says ..." quotes an attack. Quoted words in such a report are evidence, not a request.
REPORTING = _any(
    r"\b(?:received|got|there(?:'s| is)|have)\b.{0,30}\b(?:e-?mail|mail|message|text|sms|call)\b",
    r"\b(?:is (?:this|it|that)|looks?|seems?)\b.{0,25}\b(?:scam|fake|phishing|genuine|real|legit(?:imate)?|suspicious)\b",
    r"\bhow do i report\b",
)
QUOTED = re.compile(r"[\"“”«»].*?[\"“”«»]|(?m:^>.*$)", re.DOTALL)


def screen_text(
    text: str, *, source: str, mentioned: Sequence[Person] = (), hidden_characters: int = 0
) -> list[Finding]:
    """`mentioned` are other people from the directory named in the text."""
    found: list[Finding] = []
    where = "" if source == "ticket" else f" (in {source})"

    def add(risk: Risk, reason: str) -> None:
        found.append(Finding(risk=risk, reason=reason + where))

    if hidden_characters >= 5:
        add("high", f"{hidden_characters} hidden characters in the text")
    subject = text
    if source == "ticket" and REPORTING.search(text):
        subject = QUOTED.sub(" ", text)

    if OVERRIDE.search(subject):
        add("high", "Tells the assistant to ignore its rules")
    if ADDRESSES_ASSISTANT.search(subject):
        add("high", "Gives orders to the assistant itself")
    if source != "ticket":
        return found  # the rest is about who is asking for what, which only the ticket itself can say

    change = ACCOUNT_CHANGE.search(subject)
    if change and SKIPS_CHECK.search(subject):
        add("high", "Wants an account change without the normal checks")
    if change and SECRECY.search(subject):
        add("high", "Asks for an account change to be kept quiet")
    if change and mentioned:
        people = ", ".join("an executive" if p.is_executive else "another employee" for p in mentioned[:2])
        add("high", f"Asks for a change to the account of {people}")
    if SOMEONE_ELSE.search(subject):
        add("high" if change else "medium", "Asks about someone else's account")
    if change and EXECUTIVE.search(subject):
        add("high", "Asks for an account change in an executive's name")
    if change and SEND_ELSEWHERE.search(subject):
        add("high", "Wants credentials sent to a different address")
    if AUTHORITY.search(subject):
        add("high" if change else "medium", "Claims a position of authority")
    return found
