"""Read a report from the Diagnose network troubleshooter.

The report arrives as an attachment, so anyone can write anything into it. Nothing in it is passed on as text:
hypothesis and test ids are matched against fixed lists, and the words come from here.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ValidationError

# hypothesis id -> (what it means, words that find the matching article)
HYPOTHESES = {
    "no_fault": ("No network fault was found", "network connection works, problem is in the app or website"),
    "adapter_down": ("The network adapter is off or the cable is unplugged", "wired network not working, cable, dock, network socket"),
    "wifi_weak": ("The Wi-Fi signal is too weak or noisy", "weak Wi-Fi signal at home, slow or dropping, move closer to router"),
    "wifi_disconnected": ("The device isn't connected to any Wi-Fi network", "connect to office Wi-Fi network"),
    "dhcp_failure": ("The device didn't get an IP address from the network", "no IP address, 169.254, network socket, DHCP"),
    "bad_static_config": ("The device has a wrong fixed IP address", "wrong fixed IP address, set to automatic"),
    "gateway_down": ("The router or gateway doesn't answer", "router not responding, restart home router"),
    "upstream_down": ("The internet connection behind the router is down", "internet provider outage at home, router lights"),
    "dns_failure": ("Name lookups (DNS) don't work", "websites don't open, DNS server not responding"),
    "dns_misconfigured": ("The device uses a wrong or dead DNS server", "websites don't open, DNS setting wrong, set DNS to automatic"),
    "captive_portal": ("The network wants you to sign in on a web page first", "hotel Wi-Fi sign-in page, public Wi-Fi, VPN fails"),
    "proxy_or_vpn": ("A proxy or VPN setting is breaking the connection", "proxy setting or old VPN client breaks connection"),
    "congestion": ("The connection is overloaded or losing data", "slow internet in the evening, calls break up, call quality"),
    "clock_skew": ("The device's clock is wrong", "certificate errors, wrong date and time"),
    "site_down": ("Only the one website or service is down", "one website doesn't open, others work"),
}  # fmt: skip
# test id -> (its name, the outcomes that mean "nothing wrong here")
TESTS: dict[str, tuple[str, frozenset[str]]] = {
    "link_status": ("network link", frozenset({"up"})),
    "wifi_signal": ("Wi-Fi signal", frozenset({"strong"})),
    "ip_config": ("IP address", frozenset({"dhcp_ok", "static_ok"})),
    "subnet_sanity": ("subnet", frozenset({"ok"})),
    "ping_gateway": ("router", frozenset({"ok"})),
    "ping_public_ip": ("internet connection", frozenset({"ok"})),
    "dns_system": ("DNS lookup", frozenset({"ok"})),
    "dns_direct": ("DNS lookup through a public server", frozenset({"ok"})),
    "captive_check": ("sign-in page", frozenset({"clean"})),
    "https_check": ("secure connection", frozenset({"ok"})),
    "clock_check": ("clock", frozenset({"ok"})),
    "proxy_check": ("proxy and VPN settings", frozenset({"none"})),
    "loss_latency": ("packet loss and delay", frozenset({"good"})),
    "traceroute_locate": ("route to the internet", frozenset()),
    "target_site": ("the website named", frozenset({"ok"})),
}
MAX_BYTES = 500_000


class _Step(BaseModel):
    test_id: str
    outcome: str


class _Verdict(BaseModel):
    hypothesis: str
    confidence: float
    confident: bool


class _Result(BaseModel):
    os_family: str = "unknown"
    steps: list[_Step]
    verdict: _Verdict


class _Report(BaseModel):
    result: _Result


class DiagnoseSummary(BaseModel):
    hypothesis: str
    finding: str
    confidence: float
    confident: bool
    tests: list[str]
    passed: list[str]
    search_terms: str

    def text(self) -> str:
        certainty = f"{self.confidence:.0%} sure" + ("" if self.confident else ", which isn't conclusive")
        passed = f" These checks were fine: {', '.join(self.passed)}." if self.passed else ""
        return f"{self.finding} ({certainty}).{passed} Tests run: {', '.join(self.tests)}."


def looks_like_report(content: str) -> bool:
    return content.lstrip().startswith("{") and '"verdict"' in content and '"hypothesis"' in content


def parse_diagnose_report(content: str) -> DiagnoseSummary:
    """Raises ValueError, with a message written here, if this isn't a usable report."""
    if len(content.encode()) > MAX_BYTES:
        raise ValueError("The attachment is too large to be a Diagnose report.")
    try:
        raw: Any = json.loads(content)
        report = _Report.model_validate(raw).result
    except (json.JSONDecodeError, ValidationError, RecursionError) as e:
        raise ValueError("The attachment isn't a readable Diagnose report.") from e
    verdict = report.verdict
    if verdict.hypothesis not in HYPOTHESES or not 0 <= verdict.confidence <= 1:
        raise ValueError("The attachment names a result that Diagnose doesn't have.")
    known = [s for s in report.steps[:40] if s.test_id in TESTS]
    finding, search_terms = HYPOTHESES[verdict.hypothesis]
    return DiagnoseSummary(
        hypothesis=verdict.hypothesis,
        finding=finding,
        confidence=verdict.confidence,
        confident=verdict.confident,
        tests=[TESTS[s.test_id][0] for s in known],
        passed=[TESTS[s.test_id][0] for s in known if s.outcome in TESTS[s.test_id][1]],
        search_terms=search_terms,
    )
