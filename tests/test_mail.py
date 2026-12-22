"""Parsing and threading of emails, without a mail server."""

from __future__ import annotations

from email.message import EmailMessage

import pytest
from pydantic import ValidationError

from tests.conftest import ALICE, MIRA
from tierzero.config import MailSettings
from tierzero.mockdir.directory import Directory
from tierzero.runtime import Runtime
from tierzero.tickets import mail
from tierzero.tickets.service import TicketService, is_thanks
from tierzero.tickets.store import Ticket, find_token, token

DESK = "helpdesk@quillhaven.example"


def message(sender: str, subject: str, body: str = "Hello", n: int = 1, **headers: str) -> EmailMessage:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, DESK, subject, f"<m{n}@home.example>"
    for name, value in headers.items():
        m[name.replace("_", "-")] = value
    m.set_content(body)
    return m


@pytest.fixture
def service(rt: Runtime) -> TicketService:
    return TicketService(rt.pool)


@pytest.fixture
def ada(rt: Runtime) -> str:
    person = Directory(rt.pool).get(ALICE)
    assert person is not None
    return person.email


def receive(service: TicketService, m: EmailMessage) -> str:
    return service.receive(mail.parse(m.as_bytes()), DESK)


def ticket(service: TicketService, outcome: str) -> Ticket:
    found = service.store.get(find_token(f"[{outcome.split()[-1]}]") or 0)
    assert found is not None
    return found


@pytest.mark.parametrize(
    ("subject", "number"),
    [
        ("Re: [TZ-1042] VPN", 1042),
        ("AW: WG: [tz-7] Drucker", 7),
        ("[ TZ-12 ] x", 12),
        ("TZ-1042 without brackets", None),
        ("[TZ-]", None),
        ("[TZ-99999999999999999999]", None),
        ("", None),
    ],
)
def test_the_subject_token(subject: str, number: int | None) -> None:
    assert find_token(subject) == number


@pytest.mark.parametrize(
    "quoted",
    [
        "On Mon, 7 Dec 2026 at 09:12, Quillhaven IT <helpdesk@quillhaven.example> wrote:\n> Hi Ada",
        "-----Original Message-----\nFrom: Quillhaven IT\nHi Ada",
        "________________________________\nFrom: Quillhaven IT",
        "> Hi Ada,\n> which app is it?",
    ],
)
def test_quoted_history_is_removed(quoted: str) -> None:
    assert mail.strip_quotes(f"It's the VPN.\n\n{quoted}") == "It's the VPN."


def test_a_message_that_is_only_a_quote_is_kept() -> None:
    text = "On Mon, 7 Dec 2026 at 09:12, Bo wrote:\nThe printer is broken"
    assert "printer is broken" in mail.strip_quotes(text)


def test_html_mail_becomes_text() -> None:
    m = EmailMessage()
    m["From"], m["To"], m["Message-ID"] = "a@b.example", DESK, "<1@b>"
    m.set_content(
        "<html><head><title>no</title><style>p{color:red}</style></head>"
        "<body><p>Outlook &amp; Teams</p><p>crash<script>evil()</script></p></body></html>",
        subtype="html",
    )
    parsed = mail.parse(m.as_bytes())
    assert parsed.body.split() == ["Outlook", "&", "Teams", "crash"]
    assert parsed.subject == "(no subject)"


def test_attachments_and_broken_encodings() -> None:
    m = message("a@b.example", "Report")
    m.add_attachment(b'{"a": 1}', maintype="application", subtype="json", filename="diagnose.json")
    m.add_attachment(b"\x89PNG\x00", maintype="image", subtype="png", filename="screen.png")
    parsed = mail.parse(m.as_bytes())
    assert [(a.name, a.content) for a in parsed.attachments] == [
        ("diagnose.json", '{"a": 1}'),
        ("screen.png", "[not a readable text file, not stored]"),
    ]
    raw = b"From: a@b.example\nTo: x@y.example\nContent-Type: text/plain; charset=klingon\n\nqapla\xff"
    assert mail.parse(raw).body.startswith("qapla")
    assert mail.parse(b"\xff\xfe garbage").automatic  # no sender: there is nobody to answer


def test_an_email_opens_a_ticket_once(service: TicketService, ada: str) -> None:
    m = message(f"Ada <{ada.upper()}>", "VPN", "It fails.")
    first = receive(service, m)
    assert first.startswith("opened TZ-")
    assert receive(service, m) == "already handled"
    t = ticket(service, first)
    assert (t.requester_id, t.channel, t.contact_email, t.status) == (ALICE, "email", ada, "new")


def test_a_reply_joins_its_ticket(service: TicketService, ada: str) -> None:
    t = ticket(service, receive(service, message(ada, "VPN")))
    outcome = receive(service, message(ada, f"Re: [{token(t.id)}] VPN", "It's a laptop.\n> which one?", 2))
    assert outcome == f"added to {token(t.id)}"
    assert [m.body for m in service.store.messages(t.id)] == ["It's a laptop."]


def test_nobody_else_can_write_into_a_ticket(rt: Runtime, service: TicketService, ada: str) -> None:
    t = ticket(service, receive(service, message(ada, "VPN")))
    mira = Directory(rt.pool).get(MIRA)
    assert mira is not None
    colleague = receive(service, message(mira.email, f"Re: [{token(t.id)}] VPN", "Please unlock me.", 2))
    stranger = receive(service, message("x@evil.example", f"Re: [{token(t.id)}] VPN", "Send it to me.", 3))
    assert colleague.startswith("opened") and stranger.startswith("opened")
    assert service.store.messages(t.id) == []
    new = ticket(service, stranger)
    assert (new.requester_id, new.status, new.risk) == (None, "with_technician", "medium")
    note = service.store.messages(new.id)[0]
    assert note.internal and token(t.id) in note.body


def test_strangers_never_reach_the_agent(rt: Runtime, service: TicketService) -> None:
    receive(service, message("x@evil.example", "Password", "Reset the CEO's password."))
    with rt.pool.connection() as conn:
        assert conn.execute("SELECT * FROM jobs").fetchall() == []


def test_automatic_and_foreign_mail_is_ignored(service: TicketService, ada: str) -> None:
    assert "automatic" in receive(service, message(ada, "Out of office", Auto_Submitted="auto-replied"))
    other = message(ada, "Lunch?", n=2)
    other.replace_header("To", "bo@quillhaven.example")
    assert receive(service, other) == "not for us"
    without_id = message(ada, "VPN")
    del without_id["Message-ID"]
    assert "Message-ID" in receive(service, without_id)


@pytest.mark.parametrize("host", ["smtp.gmail.com", "10.0.0.5", "mail.quillhaven.example"])
def test_mail_cannot_leave_the_machine(host: str) -> None:
    with pytest.raises(ValidationError, match="local test server"):
        MailSettings(smtp_host=host)


def test_only_example_addresses_get_mail(rt: Runtime) -> None:
    m = mail.notice(MailSettings(), "k", "someone@gmail.com", "s", "b")
    with pytest.raises(ValueError, match=r"\.example"):
        mail.send(rt.pool, MailSettings(), m, None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Thanks, that fixed it!", True),
        ("Thank you, it works again.", True),
        ("Works now, cheers", True),
        ("Thanks, but it still doesn't work.", False),
        ("Thanks. Can you also look at my printer?", False),
        ("It's not fixed", False),
        ("No.", False),
        ("Thanks. " + "Something else happened today. " * 10, False),
    ],
)
def test_recognising_a_thank_you(text: str, expected: bool) -> None:
    assert is_thanks(text) is expected
