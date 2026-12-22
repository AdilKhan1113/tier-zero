"""Articles written from tickets that a person solved. The agent drafts, a technician edits and decides."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal, get_args

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from tierzero.agent.model import AgentModel, ArticleDraft
from tierzero.db import now, one
from tierzero.kb.indexer import index_articles
from tierzero.kb.models import Article, Audience
from tierzero.learning.staleness import refresh_health
from tierzero.mockdir.directory import Directory, Person
from tierzero.runtime import Runtime
from tierzero.safety.audit import audit
from tierzero.safety.redact import redact
from tierzero.safety.screen import combine, screen_text
from tierzero.tickets.store import TicketStore

KbCategory = Literal["accounts", "networking", "devices", "m365", "security", "policies"]
OWNERS = {"networking": "Network", "security": "Security"}
MIN_WORDS = 6  # "Replaced the mouse." is a fine resolution, but there's no article in it
FIRST_LEARNED_ID = 901


class DraftError(Exception):
    """The request can't be carried out. The message is safe to show."""


class DraftContent(BaseModel):
    title: str = Field(min_length=5, max_length=120)
    category: KbCategory
    systems: list[str] = Field(min_length=1, max_length=5)
    audience: Audience
    body: str = Field(min_length=20, max_length=20_000)


class KbDraft(BaseModel):
    id: int
    ticket_id: int
    status: Literal["pending", "approved", "discarded"]
    draft: DraftContent
    final: DraftContent | None
    warnings: list[str]
    closest_id: str | None
    closest_similarity: float | None
    model: str
    article_id: str | None
    decided_by: str | None
    decided_at: datetime | None
    comment: str | None
    created_at: datetime


def tidy(raw: ArticleDraft) -> DraftContent:
    """Make whatever the model wrote fit the form. The reviewer can change all of it."""
    systems = [re.sub(r"[^a-z0-9-]", "", s.lower().replace(" ", "-")) for s in raw.systems]
    title = re.sub(r"\s+", " ", raw.title).strip()[:120]
    body = raw.body.strip()[:20_000]
    return DraftContent(
        title=title if len(title) >= 5 else f"Draft: {title}",
        category=raw.category if raw.category in get_args(KbCategory) else "policies",
        systems=[s for s in systems if s][:5] or ["general"],
        audience="technician" if raw.audience == "technician" else "employee",
        body=body if len(body) >= 20 else f"{body}\n\nTODO: write this article.",
    )


class LearningService:
    def __init__(self, rt: Runtime) -> None:
        self.rt, self.pool = rt, rt.pool

    def get(self, draft_id: int) -> KbDraft:
        with self.pool.connection() as conn:
            row = conn.execute("SELECT * FROM kb_drafts WHERE id = %s", (draft_id,)).fetchone()
        if row is None:
            raise DraftError("There is no such draft.")
        return KbDraft(**row)

    def write_draft(self, ticket_id: int, model: AgentModel) -> int | None:
        """Draft an article from a resolved ticket. None if there's nothing to learn from it."""
        ticket = TicketStore(self.pool).get(ticket_id)
        if ticket is None or not ticket.resolution or ticket.linked_article or ticket.decision == "refuse":
            return None
        if len(ticket.resolution.split()) < MIN_WORDS:
            return None
        with self.pool.connection() as conn:
            if conn.execute("SELECT 1 FROM kb_drafts WHERE ticket_id = %s", (ticket_id,)).fetchone():
                return None
        # The article is for everyone, so names and addresses go before the model sees the text.
        names = [p.name for p in self._people(ticket.requester_id, ticket.resolved_by)]
        parts = [n for name in names for n in (name, *name.split())]
        problem = redact(f"{ticket.subject}\n{ticket.body}", names=parts)
        solution = redact(ticket.resolution, names=parts)
        content = tidy(model.write_article(problem, solution).value)
        found = self.rt.retriever.search(problem, audience="technician")
        best = max(found.chunks, key=lambda c: c.similarity, default=None)
        with self.pool.connection() as conn, conn.transaction():
            row = conn.execute(
                "INSERT INTO kb_drafts (ticket_id, draft, warnings, closest_id, closest_similarity, model) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id",
                (
                    ticket_id,
                    Jsonb(content.model_dump()),
                    _warnings(content),
                    best.article_id if best else None,
                    best.similarity if best else None,
                    model.name,
                ),
            ).fetchone()
            if row is None:
                return None
            audit(conn, "agent", "article_drafted", ticket_id=ticket_id, draft=row["id"])
        draft_id: int = row["id"]
        return draft_id

    def _people(self, *ids: str | None) -> list[Person]:
        directory = Directory(self.pool)
        found = [directory.get(i) for i in ids if i]
        return [p for p in found if p is not None]

    def approve(self, draft_id: int, reviewer: Person, content: DraftContent, comment: str = "") -> str:
        """Publish the reviewer's version. Returns the new article's id."""
        self._check_reviewer(reviewer)
        if "TODO" in content.title + content.body:
            raise DraftError("The text still has a TODO in it. Fill it in or remove it first.")
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("LOCK TABLE kb_drafts IN SHARE ROW EXCLUSIVE MODE")  # two approvals, two ids
            row = self._pending(conn, draft_id)
            last = one(
                conn,
                "SELECT max(substr(article_id, 4)::int) AS n FROM kb_drafts WHERE article_id IS NOT NULL",
            )["n"]
            article_id = f"KB-{max((last or 0) + 1, FIRST_LEARNED_ID)}"
            conn.execute(
                "UPDATE kb_drafts SET status = 'approved', final = %s, article_id = %s, decided_by = %s, "
                "decided_at = now(), comment = %s WHERE id = %s",
                (Jsonb(content.model_dump()), article_id, reviewer.employee_id, comment.strip(), draft_id),
            )
            audit(
                conn,
                reviewer.employee_id,
                "article_approved",
                ticket_id=row["ticket_id"],
                draft=draft_id,
                article=article_id,
                edited=content.model_dump() != row["draft"],
            )
        self.index_approved()
        return article_id

    def discard(self, draft_id: int, reviewer: Person, comment: str) -> None:
        self._check_reviewer(reviewer)
        if not comment.strip():
            raise DraftError("Say why the draft is discarded.")
        with self.pool.connection() as conn, conn.transaction():
            row = self._pending(conn, draft_id)
            conn.execute(
                "UPDATE kb_drafts SET status = 'discarded', decided_by = %s, decided_at = now(), comment = %s "
                "WHERE id = %s",
                (reviewer.employee_id, comment.strip(), draft_id),
            )
            audit(
                conn,
                reviewer.employee_id,
                "article_discarded",
                ticket_id=row["ticket_id"],
                draft=draft_id,
                comment=comment.strip(),
            )

    def index_approved(self) -> int:
        """Index approved drafts that aren't searchable yet. Safe to repeat, so a crash in between does no harm."""
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT d.article_id, d.final, d.decided_at FROM kb_drafts d "
                "LEFT JOIN kb_articles a ON a.id = d.article_id WHERE d.status = 'approved' AND a.id IS NULL"
            ).fetchall()
        articles = [
            _article(r["article_id"], DraftContent(**r["final"]), r["decided_at"].date()) for r in rows
        ]
        if articles:
            index_articles(
                self.pool,
                self.rt.embedder,
                self.rt.settings.chunking,
                articles,
                source="learned",
                prune=False,
            )
        return len(articles)

    def review_article(self, article_id: str, reviewer: Person, *, retire: bool, comment: str) -> None:
        """A person has looked at a flagged article. The count starts again, or the article leaves the search."""
        self._check_reviewer(reviewer)
        if not comment.strip():
            raise DraftError("Say what you checked.")
        with self.pool.connection() as conn, conn.transaction():
            changed = conn.execute(
                "UPDATE kb_articles SET retired_at = CASE WHEN %(retire)s THEN now() END, "
                "last_reviewed = CASE WHEN %(retire)s THEN last_reviewed ELSE %(today)s END WHERE id = %(id)s",
                {"retire": retire, "today": now().date(), "id": article_id},
            ).rowcount
            if not changed:
                raise DraftError(f"There is no article {article_id}.")
            result = "retired" if retire else "still correct"
            conn.execute(
                "INSERT INTO article_reviews (article_id, reviewed_by, result, comment) VALUES (%s, %s, %s, %s)",
                (article_id, reviewer.employee_id, result, comment.strip()),
            )
            audit(conn, reviewer.employee_id, "article_reviewed", article=article_id, result=result)
        refresh_health(self.pool, self.rt.settings.staleness)

    @staticmethod
    def _check_reviewer(person: Person) -> None:
        if not person.is_staff:
            raise DraftError("Only a technician can change the knowledge base.")

    @staticmethod
    def _pending(conn: Any, draft_id: int) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM kb_drafts WHERE id = %s FOR UPDATE", (draft_id,)).fetchone()
        if row is None:
            raise DraftError("There is no such draft.")
        if row["status"] != "pending":
            raise DraftError(f"This draft has already been {row['status']}.")
        found: dict[str, Any] = row
        return found


def _article(article_id: str, c: DraftContent, day: date) -> Article:
    return Article(
        id=article_id, last_reviewed=day, owner_team=OWNERS.get(c.category, "Service Desk"), **c.model_dump()
    )


def _warnings(content: DraftContent) -> list[str]:
    """An article is read by the agent later, so orders hidden in a ticket mustn't slip into one."""
    found = combine(screen_text(content.body, source="ticket")).reasons
    warnings = [f"Check the text: {reason}" for reason in found]
    if "TODO" in content.body:
        warnings.append("Something is missing, look for TODO")
    return warnings
