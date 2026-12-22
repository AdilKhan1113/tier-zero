"""Which articles have stopped working?

Every answered ticket is a small test of the articles it cited: the employee was happy, or came back. With a
Beta(1, 1) prior the failure rate of an article has the posterior Beta(1 + failed, 1 + helped). An article is flagged
once it's likely (90%) that it fails more often than is acceptable (30%). Both numbers are settings. docs/EVAL.md has
the reasoning.
"""

from __future__ import annotations

from math import comb

from pydantic import BaseModel

from tierzero.config import StalenessSettings
from tierzero.db import Conn, Pool
from tierzero.safety.audit import audit


def tail(a: int, b: int, x: float) -> float:
    """P(X > x) for X ~ Beta(a, b) with whole a and b.

    It equals the chance of fewer than `a` heads in a + b - 1 tosses of a coin that lands heads with probability x.
    So a short exact sum is enough, and no statistics library is needed.
    """
    n = a + b - 1
    return sum(comb(n, k) * x**k * (1 - x) ** (n - k) for k in range(a))


def quantile(a: int, b: int, q: float) -> float:
    """The x with P(X <= x) = q, by halving the interval until it's far smaller than anything we show."""
    low, high = 0.0, 1.0
    for _ in range(40):
        middle = (low + high) / 2
        if 1 - tail(a, b, middle) < q:
            low = middle
        else:
            high = middle
    return (low + high) / 2


class Health(BaseModel):
    helped: int
    failed: int
    mean: float
    low: float
    high: float
    p_bad: float
    flagged: bool


def assess(helped: int, failed: int, cfg: StalenessSettings) -> Health:
    a, b = 1 + failed, 1 + helped
    p_bad = tail(a, b, cfg.failure_rate_threshold)
    return Health(
        helped=helped,
        failed=failed,
        mean=a / (a + b),
        low=quantile(a, b, 0.025),
        high=quantile(a, b, 0.975),
        p_bad=p_bad,
        flagged=p_bad > cfg.probability_threshold and helped + failed >= cfg.min_outcomes,
    )


def record_outcome(conn: Conn, ticket: str, article_ids: list[str], helped: bool) -> None:
    """One ticket counts once per article. If somebody comes back after all, the later news wins."""
    conn.execute(
        "INSERT INTO article_outcomes (article_id, ticket, helped, at) "
        "SELECT id, %s, %s, now() FROM kb_articles WHERE id = ANY(%s) "
        "ON CONFLICT (article_id, ticket) DO UPDATE SET helped = EXCLUDED.helped, at = EXCLUDED.at",
        (ticket, helped, article_ids),
    )


def refresh_health(pool: Pool, cfg: StalenessSettings) -> list[str]:
    """Work out every article's health again. Returns the articles that are newly flagged."""
    new = []
    with pool.connection() as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(727005)")
        conn.execute(
            "INSERT INTO article_outcomes (article_id, ticket, helped, at) "
            "SELECT a.id, h.id, h.outcome = 'confirmed', h.opened_at "
            "FROM history_tickets h JOIN kb_articles a ON a.id = ANY(h.article_ids) ON CONFLICT DO NOTHING"
        )
        rows = conn.execute(
            """
            SELECT a.id, a.retired_at IS NOT NULL AS retired, coalesce(h.flagged, false) AS was_flagged,
                   count(o.ticket) FILTER (WHERE o.helped) AS helped,
                   count(o.ticket) FILTER (WHERE NOT o.helped) AS failed
            FROM kb_articles a
            LEFT JOIN article_health h ON h.article_id = a.id
            LEFT JOIN article_outcomes o ON o.article_id = a.id AND o.at > coalesce(
                (SELECT max(r.at) FROM article_reviews r WHERE r.article_id = a.id), '-infinity')
            GROUP BY a.id, h.flagged ORDER BY a.id
            """
        ).fetchall()
        for r in rows:
            health = assess(r["helped"], r["failed"], cfg)
            health.flagged = health.flagged and not r["retired"]
            conn.execute(
                """
                INSERT INTO article_health (article_id, helped, failed, mean, low, high, p_bad, flagged,
                                            flagged_since)
                VALUES (%(id)s, %(helped)s, %(failed)s, %(mean)s, %(low)s, %(high)s, %(p_bad)s, %(flagged)s,
                        CASE WHEN %(flagged)s THEN now() END)
                ON CONFLICT (article_id) DO UPDATE SET helped = EXCLUDED.helped, failed = EXCLUDED.failed,
                    mean = EXCLUDED.mean, low = EXCLUDED.low, high = EXCLUDED.high, p_bad = EXCLUDED.p_bad,
                    flagged = EXCLUDED.flagged, updated_at = now(), flagged_since = CASE
                        WHEN EXCLUDED.flagged THEN coalesce(article_health.flagged_since, now()) END
                """,
                {"id": r["id"], **health.model_dump()},
            )
            if health.flagged and not r["was_flagged"]:
                new.append(r["id"])
                audit(
                    conn,
                    "system",
                    "article_flagged",
                    article=r["id"],
                    helped=health.helped,
                    failed=health.failed,
                    p_bad=round(health.p_bad, 4),
                )
    return new
