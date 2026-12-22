"""What an employee can do. Every ticket lookup checks the owner, and a stranger's ticket looks like none at all."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from tierzero.agent.allowance import allowance
from tierzero.api.auth import COOKIE, Me, Rt, set_cookie
from tierzero.kb.models import Audience
from tierzero.mockdir.directory import Directory, Person
from tierzero.online import Online, check_room
from tierzero.runtime import Runtime
from tierzero.tickets.mail import MAX_ATTACHMENT, MAX_ATTACHMENTS
from tierzero.tickets.service import TicketService
from tierzero.tickets.store import NewAttachment, Ticket

router = APIRouter(prefix="/api")

# The people of the demo story. Anyone else in the directory can be picked by id.
DEMO_PEOPLE = {
    "QF0013": "Account is locked. Start the demo here",
    "QF0100": "An ordinary employee",
    "QF0006": "Service desk technician, approves changes",
    "QF0012": "Security analyst",
    "QF0005": "IT lead, gets the daily summary",
}


class PersonOut(BaseModel):
    employee_id: str
    name: str
    title: str
    location: str
    is_staff: bool

    @classmethod
    def of(cls, p: Person) -> PersonOut:
        return cls(
            employee_id=p.employee_id, name=p.name, title=p.title, location=p.location, is_staff=p.is_staff
        )


class DemoPerson(PersonOut):
    note: str


class Login(BaseModel):
    employee_id: str


@router.get("/demo/people")
def demo_people(rt: Rt) -> list[DemoPerson]:
    directory = Directory(rt.pool)
    people = [(directory.get(i), note) for i, note in DEMO_PEOPLE.items()]
    return [DemoPerson(**PersonOut.of(p).model_dump(), note=note) for p, note in people if p]


class SharedKey(BaseModel):
    """What a visitor should know before writing a ticket: who reads it, and who will answer."""

    model: str
    company: Literal["Anthropic", "Google"] | None  # None: a local model, and nothing leaves the server
    left: int
    per_day: int
    answering: Literal["model", "rules"]
    paused: bool


@router.get("/demo/shared-key")
def shared_key(rt: Rt) -> SharedKey | None:
    """Nothing if the mode is off, or if there is no model that could be shared."""
    shared, model = rt.settings.shared_key, rt.settings.model
    provider = model.resolved_provider()
    if not shared.enabled or provider == "baseline":
        return None
    with rt.pool.connection() as conn:
        a = allowance(conn, shared, model.model_name())
    return SharedKey(
        model=model.model_name(),
        company={"anthropic": "Anthropic", "google": "Google"}.get(provider),
        left=a.left,
        per_day=a.per_day,
        answering="model" if a.open else "rules",
        paused=a.paused,
    )


class OnlineDemo(BaseModel):
    used: bool  # by a visitor, since the last fresh start
    source: str  # where the code is, or empty


@router.get("/demo/online")
def online_demo(request: Request) -> OnlineDemo | None:
    """Nothing on your own machine. Online, all visitors share one demo."""
    online: Online | None = request.app.state.online
    return OnlineDemo(used=online.used, source=online.settings.source_url) if online else None


@router.post("/demo/start-over")
def start_over(request: Request) -> dict[str, bool]:
    online: Online | None = request.app.state.online
    if online is None:
        raise HTTPException(404, "This is only possible in the online demo.")
    online.start_over()
    return {"ok": True}


def room(request: Request, rt: Rt) -> None:
    if request.app.state.online:
        check_room(rt)


@router.post("/login")
def login(body: Login, response: Response, rt: Rt) -> PersonOut:
    person = Directory(rt.pool).get(body.employee_id.strip().upper())
    if person is None or person.account_status == "disabled":
        raise HTTPException(404, "Nobody with an active account has this id.")
    set_cookie(response, rt.settings, person.employee_id)
    return PersonOut.of(person)


@router.post("/logout")
def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(person: Me) -> PersonOut:
    return PersonOut.of(person)


# ---- tickets ----


class AttachmentIn(BaseModel):
    name: str = Field(max_length=200)
    content: str = Field(max_length=MAX_ATTACHMENT)


Attachments = Annotated[list[AttachmentIn], Field(max_length=MAX_ATTACHMENTS)]


class NewTicket(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    attachments: Attachments = []


class NewMessage(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)
    attachments: Attachments = []


class Code(BaseModel):
    code: str = Field(max_length=20)


class TicketRow(BaseModel):
    id: int
    subject: str
    status: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    id: int
    author: Literal["employee", "agent", "technician", "system"]
    name: str
    body: str
    internal: bool
    created_at: datetime


class TicketOut(TicketRow):
    body: str
    close_reason: str | None
    attachments: list[str]
    messages: list[MessageOut]


AUTHORS = {"agent": "Tier Zero (automated assistant)", "system": "Tier Zero"}


def messages_out(rt: Runtime, tickets: TicketService, ticket_id: int, *, internal: bool) -> list[MessageOut]:
    directory = Directory(rt.pool)
    messages = tickets.store.messages(ticket_id, internal=internal)
    people = {i: directory.get(i) for i in {m.author_id for m in messages if m.author_id}}
    out = []
    for m in messages:
        person = people.get(m.author_id or "")
        name = AUTHORS.get(m.author) or (person.name if person else "Unknown")
        out.append(MessageOut(**m.model_dump(exclude={"ticket_id", "author_id"}), name=name))
    return out


def own_ticket(rt: Runtime, person: Person, ticket_id: int) -> Ticket:
    ticket = TicketService(rt.pool).store.get(ticket_id)
    if ticket is None or ticket.requester_id != person.employee_id:
        raise HTTPException(404, "There is no such ticket.")
    return ticket


@router.get("/tickets")
def my_tickets(person: Me, rt: Rt) -> list[TicketRow]:
    with rt.pool.connection() as conn:
        rows = conn.execute(
            "SELECT id, subject, status, created_at, updated_at FROM tickets WHERE requester_id = %s "
            "AND channel IN ('portal', 'email') ORDER BY id DESC LIMIT 100",
            (person.employee_id,),
        ).fetchall()
    return [TicketRow(**r) for r in rows]


@router.post("/tickets", status_code=201, dependencies=[Depends(room)])
def submit(body: NewTicket, person: Me, rt: Rt) -> dict[str, int]:
    files = [NewAttachment(**a.model_dump()) for a in body.attachments]
    return {"id": TicketService(rt.pool).submit(person, body.subject, body.body, files)}


@router.get("/tickets/{ticket_id}")
def my_ticket(ticket_id: int, person: Me, rt: Rt) -> TicketOut:
    ticket = own_ticket(rt, person, ticket_id)
    tickets = TicketService(rt.pool)
    return TicketOut(
        **ticket.model_dump(include=set(TicketRow.model_fields) | {"body", "close_reason"}),
        attachments=[a.name for a in tickets.store.attachments(ticket_id)],
        messages=messages_out(rt, tickets, ticket_id, internal=False),
    )


@router.post("/tickets/{ticket_id}/messages", status_code=201, dependencies=[Depends(room)])
def reply(ticket_id: int, body: NewMessage, person: Me, rt: Rt) -> dict[str, bool]:
    own_ticket(rt, person, ticket_id)
    files = [NewAttachment(**a.model_dump()) for a in body.attachments]
    TicketService(rt.pool).employee_reply(ticket_id, person, body.body, files)
    return {"ok": True}


@router.post("/tickets/{ticket_id}/code")
def enter_code(ticket_id: int, body: Code, person: Me, rt: Rt) -> dict[str, str]:
    own_ticket(rt, person, ticket_id)
    return {"result": TicketService(rt.pool).verify(ticket_id, person, body.code)}


@router.post("/tickets/{ticket_id}/new-code")
def new_code(ticket_id: int, person: Me, rt: Rt) -> dict[str, str]:
    own_ticket(rt, person, ticket_id)
    return {"result": TicketService(rt.pool).new_code(ticket_id, person)}


class PhoneMessage(BaseModel):
    id: int
    body: str
    sent_at: datetime


@router.get("/phone")
def phone(person: Me, rt: Rt) -> list[PhoneMessage]:
    """Demo only: what the mock text message service sent to this person's registered phone."""
    with rt.pool.connection() as conn:
        rows = conn.execute(
            "SELECT id, body, sent_at FROM mock_phone_messages WHERE employee_id = %s ORDER BY id DESC LIMIT 3",
            (person.employee_id,),
        ).fetchall()
    return [PhoneMessage(**r) for r in rows]


# ---- articles ----


class Section(BaseModel):
    number: int
    text: str


class ArticleOut(BaseModel):
    id: str
    title: str
    category: str
    audience: Audience
    last_reviewed: datetime
    owner_team: str
    source: Literal["seed", "learned"]
    retired: bool
    sections: list[Section]


def without_overlap(previous: str, text: str) -> str:
    """Long sections are stored with a small overlap, which a reader shouldn't see twice."""
    for size in range(min(len(previous), len(text)), 20, -1):
        if previous.endswith(text[:size]):
            return text[size:].lstrip()
    return text


@router.get("/kb/{article_id}")
def article(article_id: str, person: Me, rt: Rt) -> ArticleOut:
    with rt.pool.connection() as conn:
        a = conn.execute("SELECT * FROM kb_articles WHERE id = %s", (article_id,)).fetchone()
        if a is None or (a["audience"] == "technician" and not person.is_staff):
            raise HTTPException(404, "There is no such article.")
        chunks = conn.execute(
            "SELECT section AS number, text FROM kb_chunks WHERE article_id = %s ORDER BY section",
            (article_id,),
        ).fetchall()
    sections, previous = [], ""
    for c in chunks:
        sections.append(Section(number=c["number"], text=without_overlap(previous, c["text"])))
        previous = c["text"]
    return ArticleOut(
        **{k: a[k] for k in ("id", "title", "category", "audience", "last_reviewed", "owner_team", "source")},
        retired=a["retired_at"] is not None,
        sections=sections,
    )
