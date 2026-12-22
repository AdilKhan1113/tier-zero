from __future__ import annotations

from itertools import product

import numpy as np
import pytest

from tests.conftest import TECHNICIAN
from tierzero.config import StalenessSettings
from tierzero.eval.report import write_report
from tierzero.eval.run_learning import chance_flagged, run_learning
from tierzero.learning.drafts import DraftError, LearningService
from tierzero.learning.staleness import assess, quantile, record_outcome, refresh_health, tail
from tierzero.mockdir.directory import Directory, Person
from tierzero.runtime import Runtime

CFG = StalenessSettings()


def by_integration(a: int, b: int, x: float) -> float:
    """P(X > x) the slow way: add up the density x^(a-1) (1-x)^(b-1) on a fine grid."""
    grid = (np.arange(200_000) + 0.5) / 200_000
    density = grid ** (a - 1) * (1 - grid) ** (b - 1)
    return float(density[grid > x].sum() / density.sum())


@pytest.mark.parametrize(("helped", "failed"), list(product([0, 1, 4, 20], [0, 1, 3, 9])))
@pytest.mark.parametrize("x", [0.1, 0.3, 0.65])
def test_the_closed_form_matches_direct_integration(helped: int, failed: int, x: float) -> None:
    a, b = 1 + failed, 1 + helped
    assert tail(a, b, x) == pytest.approx(by_integration(a, b, x), abs=1e-4)


def test_values_worked_out_by_hand() -> None:
    assert tail(1, 1, 0.3) == pytest.approx(0.7)  # no data: the flat prior
    assert tail(2, 1, 0.3) == pytest.approx(1 - 0.3**2)  # one failure
    assert tail(1, 2, 0.3) == pytest.approx(0.7**2)  # one success
    assert quantile(1, 1, 0.025) == pytest.approx(0.025)
    assert quantile(1, 1, 0.975) == pytest.approx(0.975)


def test_quantiles_undo_the_tail() -> None:
    for a, b in ((10, 3), (2, 9), (5, 5)):
        for q in (0.025, 0.5, 0.975):
            assert 1 - tail(a, b, quantile(a, b, q)) == pytest.approx(q)


@pytest.mark.parametrize(
    ("helped", "failed", "flagged"),
    [
        (0, 0, False),
        (0, 1, False),  # P is 0.91 here, but one unlucky ticket isn't a pattern
        (0, 2, False),
        (0, 3, True),
        (2, 9, True),
        (2, 1, False),
        (8, 1, False),
        (70, 30, False),  # exactly at the limit isn't over it
        (50, 50, True),
    ],
)
def test_when_an_article_is_flagged(helped: int, failed: int, flagged: bool) -> None:
    assert assess(helped, failed, CFG).flagged is flagged


def test_the_interval_surrounds_the_mean_and_shrinks() -> None:
    few, many = assess(8, 2, CFG), assess(80, 20, CFG)
    for h in (few, many):
        assert h.low < h.mean < h.high
    assert many.high - many.low < few.high - few.low


def health(rt: Runtime, article: str) -> dict[str, object]:
    with rt.pool.connection() as conn:
        row = conn.execute("SELECT * FROM article_health WHERE article_id = %s", (article,)).fetchone()
    assert row is not None
    return row


def test_simulated_usage_flags_exactly_the_outdated_articles(rt: Runtime) -> None:
    with rt.pool.connection() as conn:
        flagged = [
            r["article_id"] for r in conn.execute("SELECT * FROM article_health WHERE flagged ORDER BY 1")
        ]
        events = conn.execute(
            "SELECT details->>'article' AS a FROM audit_log WHERE event = 'article_flagged'"
        )
        assert sorted(r["a"] for r in events) == flagged
    assert flagged == ["KB-031", "KB-041"]
    assert refresh_health(rt.pool, CFG) == []  # nothing new the second time


@pytest.fixture
def lead(rt: Runtime) -> Person:
    found = Directory(rt.pool).get(TECHNICIAN)
    assert found is not None
    return found


def test_a_review_starts_the_count_again(rt: Runtime, lead: Person) -> None:
    service = LearningService(rt)
    with pytest.raises(DraftError, match="what you checked"):
        service.review_article("KB-041", lead, retire=False, comment="")
    service.review_article("KB-041", lead, retire=False, comment="New server name is in the text now.")
    row = health(rt, "KB-041")
    assert (row["helped"], row["failed"], row["flagged"]) == (0, 0, False)
    with rt.pool.connection() as conn:
        for n in range(3):
            record_outcome(conn, f"TZ-{n}", ["KB-041"], helped=False)
        conn.execute("UPDATE article_outcomes SET at = at + interval '1 minute' WHERE ticket LIKE 'TZ-%%'")
    assert refresh_health(rt.pool, CFG) == ["KB-041"]


def test_a_retired_article_leaves_the_search_but_stays_on_record(rt: Runtime, lead: Person) -> None:
    query = "Add a network printer by typing the print server"
    assert "KB-041" in {c.article_id for c in rt.retriever.search(query).chunks}
    LearningService(rt).review_article("KB-041", lead, retire=True, comment="The server is gone.")
    assert "KB-041" not in {c.article_id for c in rt.retriever.search(query).chunks}
    assert health(rt, "KB-041")["flagged"] is False
    rt.index()  # indexing the files again doesn't bring it back
    assert "KB-041" not in {c.article_id for c in rt.retriever.search(query).chunks}


def test_the_latest_news_about_a_ticket_counts(rt: Runtime) -> None:
    before = health(rt, "KB-014")
    with rt.pool.connection() as conn:
        record_outcome(conn, "TZ-1", ["KB-014", "KB-999"], helped=True)
        record_outcome(conn, "TZ-1", ["KB-014"], helped=False)
    refresh_health(rt.pool, CFG)
    after = health(rt, "KB-014")
    assert (after["helped"], after["failed"]) == (before["helped"], before["failed"] + 1)  # type: ignore[operator]


def test_the_exact_error_rates_match_a_simulation() -> None:
    random = np.random.default_rng(7)
    for rate in (0.2, 0.5):
        runs = 4000
        failures = (random.random((runs, 20)) < rate).cumsum(axis=1)
        table = {(n, f): assess(n - f, f, CFG).flagged for n in range(1, 21) for f in range(n + 1)}
        hits = sum(any(table[n, int(f)] for n, f in enumerate(row, 1)) for row in failures)
        assert chance_flagged(rate, 20, CFG) == pytest.approx(hits / runs, abs=0.03)


def test_the_replay_and_its_report(rt: Runtime) -> None:
    run = run_learning(rt.settings)
    assert [(f.article, f.outdated) for f in run.flagged] == [("KB-031", True), ("KB-041", True)]
    text = write_report(rt.settings.docs_dir).read_text(encoding="utf-8")
    assert "found 2 of the 2 articles" in text
    assert "flagged 0 of the" in text
