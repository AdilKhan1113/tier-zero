"""Email in and out, against the local Mailpit server only.

An address isn't an identity, because anyone can write anything into a From line. So an email can open a ticket and
add to its own ticket, and never more than that. Account changes need a code sent to the registered phone.
"""

from __future__ import annotations

import email
import email.policy
import poplib
import re
import smtplib
from email.message import EmailMessage, MIMEPart
from email.utils import format_datetime, parseaddr
from html.parser import HTMLParser

from pydantic import BaseModel

from tierzero.config import MailSettings
from tierzero.db import Conn, Pool, now
from tierzero.tickets.store import NewAttachment, Ticket, token

MAX_ATTACHMENT = 500_000
MAX_ATTACHMENTS = 5
TEXT_TYPES = ("text/", "application/json", "application/xml")
# Where the quoted history starts in a reply from the usual mail clients.
QUOTE_START = re.compile(
    r"^(?:On .{5,200}wrote:|-{2,} ?Original Message ?-{2,}|From: .+|_{10,}|Tier Zero, the automated assistant.*)\s*$",
    re.IGNORECASE | re.MULTILINE,
)


class Incoming(BaseModel):
    message_id: str
    sender: str
    recipients: list[str]
    subject: str
    body: str
    attachments: list[NewAttachment]
    automatic: (
        bool  # an out-of-office reply or a bounce: never answered, so two robots can't write to each other
    )


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "head"):
            self.skip += 1
        elif tag in ("br", "p", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head"):
            self.skip = max(self.skip - 1, 0)

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return "".join(parser.parts).strip()


def strip_quotes(body: str) -> str:
    """Only what the person wrote now, without the conversation quoted below it."""
    match = QUOTE_START.search(body)
    if match and body[: match.start()].strip():
        body = body[: match.start()]
    lines = [line for line in body.splitlines() if not line.startswith(">")]
    return "\n".join(lines).strip()


def _content(part: MIMEPart) -> str:
    """The text of one part. A broken character set or encoding must not stop the mailbox."""
    raw = part.get_payload(decode=True)
    if not isinstance(raw, bytes):
        return ""
    try:
        return raw.decode(part.get_content_charset() or "utf-8", errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def parse(raw: bytes) -> Incoming:
    message = email.message_from_bytes(raw, policy=email.policy.default)
    plain = message.get_body(("plain",))
    html = message.get_body(("html",))
    body = _content(plain) if plain else html_to_text(_content(html)) if html else ""
    attachments = []
    for part in list(message.iter_attachments())[:MAX_ATTACHMENTS]:
        name = part.get_filename() or "attachment"
        text = _content(part) if part.get_content_type().startswith(TEXT_TYPES) else ""
        readable = bool(text) and len(text) <= MAX_ATTACHMENT
        attachments.append(
            NewAttachment(name=name, content=text if readable else "[not a readable text file, not stored]")
        )
    automatic = message.get("Auto-Submitted", "no").lower() != "no" or bool(message.get("X-Autoreply"))
    return Incoming(
        message_id=str(message.get("Message-ID", "")).strip(),
        sender=parseaddr(str(message.get("From", "")))[1].lower(),
        recipients=[a.addr_spec.lower() for h in message.get_all("To", []) for a in h.addresses],
        subject=re.sub(r"\s+", " ", str(message.get("Subject", ""))).strip() or "(no subject)",
        body=strip_quotes(body),
        attachments=attachments,
        automatic=automatic or parseaddr(str(message.get("From", "")))[1] == "",
    )


def fetch_new(pool: Pool, cfg: MailSettings) -> list[tuple[str, bytes]]:
    """(uid, raw message) for everything not seen before, oldest first. Mail stays on the server, so the whole
    conversation can be read in Mailpit."""
    box = poplib.POP3(cfg.pop3_host, cfg.pop3_port, timeout=10)
    try:
        box.user(cfg.pop3_user)
        box.pass_(cfg.pop3_password)
        listed = [line.decode().split(" ", 1) for line in box.uidl()[1]]
        with pool.connection() as conn:
            uids = [uid for _, uid in listed]
            seen = {r["uid"] for r in conn.execute("SELECT uid FROM pop3_seen WHERE uid = ANY(%s)", (uids,))}
        new = [(uid, b"\r\n".join(box.retr(int(n))[1])) for n, uid in listed if uid not in seen]
    finally:
        box.quit()
    return list(reversed(new))  # Mailpit lists the newest first


def outgoing(
    cfg: MailSettings, ticket: Ticket, message_id: int, body: str, reply_to: str | None
) -> EmailMessage:
    m = EmailMessage()
    m["From"] = f"Quillhaven IT <{cfg.address}>"
    m["To"] = ticket.contact_email
    m["Subject"] = f"[{token(ticket.id)}] {ticket.subject}"
    m["Date"] = format_datetime(now())
    m["Message-ID"] = f"<{token(ticket.id).lower()}-{message_id}@quillhaven.example>"
    m["Auto-Submitted"] = "auto-replied"
    if reply_to:
        m["In-Reply-To"] = reply_to
        m["References"] = reply_to
    m.set_content(body)
    return m


def send(pool: Pool, cfg: MailSettings, message: EmailMessage, ticket_id: int | None) -> bool:
    """Send once. The row is written first and only kept if sending works, so a retry doesn't send again."""
    if not cfg.enabled:
        return False
    to, message_id = str(message["To"]), str(message["Message-ID"])
    if not to.endswith(".example"):
        raise ValueError("mail is only sent to .example addresses, which don't exist on the internet")
    with pool.connection() as conn, conn.transaction():
        fresh = conn.execute(
            "INSERT INTO email_messages (message_id, direction, ticket_id, address, subject, outcome) "
            "VALUES (%s, 'out', %s, %s, %s, 'sent') ON CONFLICT DO NOTHING",
            (message_id, ticket_id, to, str(message["Subject"])),
        ).rowcount
        if fresh:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10) as smtp:
                smtp.send_message(message)
    return bool(fresh)


def notice(cfg: MailSettings, key: str, to: str, subject: str, body: str) -> EmailMessage:
    """A message to IT staff, such as an SLA warning. `key` makes it unique."""
    m = EmailMessage()
    m["From"] = f"Quillhaven IT <{cfg.address}>"
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = format_datetime(now())
    m["Message-ID"] = f"<{key}@quillhaven.example>"
    m["Auto-Submitted"] = "auto-generated"
    m.set_content(body)
    return m


def last_incoming(conn: Conn, ticket_id: int) -> str | None:
    row = conn.execute(
        "SELECT message_id FROM email_messages WHERE ticket_id = %s AND direction = 'in' ORDER BY at DESC LIMIT 1",
        (ticket_id,),
    ).fetchone()
    return row["message_id"] if row else None
