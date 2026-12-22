from __future__ import annotations

import math
import os
import subprocess
import sys

import numpy as np
import pytest

from tierzero.retrieval.embeddings import DIMENSIONS, HashEmbedder, get_embedder, split_windows
from tierzero.retrieval.fusion import reciprocal_rank_fusion
from tierzero.retrieval.reranker import get_reranker
from tierzero.retrieval.search import KEYWORD_SQL, Retriever
from tierzero.runtime import Runtime


def test_rrf_matches_the_formula() -> None:
    fused = dict(reciprocal_rank_fusion([["a", "b", "c"], ["c", "a"]], k=60))
    assert fused["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert fused["c"] == pytest.approx(1 / 63 + 1 / 61)
    assert fused["b"] == pytest.approx(1 / 62)


def test_rrf_orders_best_first_and_breaks_ties_by_id() -> None:
    assert [i for i, _ in reciprocal_rank_fusion([["b"], ["a"]])] == ["a", "b"]
    assert reciprocal_rank_fusion([]) == []


def test_windows_cover_every_token_and_keep_the_special_ones() -> None:
    ids = [101, *range(1000, 1700), 102]
    windows = split_windows(ids, 256)
    assert all(len(w) <= 256 and w[0] == 101 and w[-1] == 102 for w in windows)
    assert {t for w in windows for t in w} == set(ids)
    assert split_windows(ids[:200], 256) == [ids[:200]]


def test_hash_embedder_is_normalised_and_ranks_similar_text_higher() -> None:
    e = HashEmbedder()
    vpn, vpn2, lunch = e.embed(["the vpn is broken", "vpn broken again", "lunch menu for friday"])
    assert vpn.shape == (DIMENSIONS,)
    assert np.linalg.norm(vpn) == pytest.approx(1.0, abs=1e-5)
    assert vpn @ vpn2 > vpn @ lunch


def test_unknown_models_are_named_in_the_error(tmp_path: object) -> None:
    from pathlib import Path

    with pytest.raises(ValueError, match="unknown embedding model 'nope'"):
        get_embedder("nope", Path(str(tmp_path)))
    with pytest.raises(ValueError, match="unknown reranker 'nope'"):
        get_reranker("nope", Path(str(tmp_path)))
    assert get_reranker("none", Path(str(tmp_path))) is None


def test_bm25_in_sql_matches_a_direct_calculation(rt: Runtime) -> None:
    query = "vpn authentication failed"
    with rt.pool.connection() as conn:
        rows = conn.execute(
            "SELECT id, length, (SELECT jsonb_object_agg(term, tf) FROM kb_terms WHERE chunk_id = c.id) AS tf "
            "FROM kb_chunks c"
        ).fetchall()
        terms = conn.execute(
            "SELECT DISTINCT unnest(tsvector_to_array(to_tsvector('english', %s))) AS t", (query,)
        ).fetchall()
        got = conn.execute(
            KEYWORD_SQL,  # type: ignore[arg-type]
            {"query": query, "audience": "technician", "category": None, "limit": 20},
        ).fetchall()
    n = len(rows)
    average = sum(r["length"] for r in rows) / n

    def bm25(row: dict[str, object]) -> float:
        total = 0.0
        for t in (r["t"] for r in terms):
            df = sum(t in r["tf"] for r in rows)
            tf = row["tf"].get(t, 0)  # type: ignore[attr-defined]
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            total += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * row["length"] / average))  # type: ignore[operator]
        return total

    expected = {r["id"]: bm25(r) for r in rows}
    assert len(got) > 5
    for r in got:
        assert float(r["score"]) == pytest.approx(expected[r["id"]], rel=1e-6)
    best = sorted(expected.values(), reverse=True)[: len(got)]
    assert [float(r["score"]) for r in got] == pytest.approx(best, rel=1e-6)


@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid"])
def test_employees_never_get_technician_articles(rt: Runtime, mode: str) -> None:
    query = "unlock account directory console technician procedure reset password for a user"
    as_technician = rt.retriever.search(query, audience="technician", mode=mode, top_k=20)  # type: ignore[arg-type]
    as_employee = rt.retriever.search(query, audience="employee", mode=mode, top_k=20)  # type: ignore[arg-type]
    assert "technician" in {c.audience for c in as_technician.chunks}
    assert {c.audience for c in as_employee.chunks} == {"employee"}


def test_the_newer_of_two_conflicting_articles_wins_and_the_conflict_is_reported(rt: Runtime) -> None:
    with rt.pool.connection() as conn:
        conn.execute("DELETE FROM kb_related")
        conn.execute("INSERT INTO kb_related VALUES ('KB-031','KB-032',0.9),('KB-032','KB-031',0.9)")
    query = "VPN authentication failed QuillConnect TunnelGate connect remote access"
    found = rt.retriever.search(query, top_k=8)
    articles = {c.article_id for c in found.chunks}
    assert "KB-032" in articles
    assert "KB-031" not in articles
    assert [(c.newer, c.older) for c in found.conflicts] == [("KB-032", "KB-031")]
    assert "The newer one was used" in found.conflicts[0].describe()
    both = rt.retriever.search(query, top_k=8, prefer_newer=False)
    assert "KB-031" in {c.article_id for c in both.chunks}


def test_reranker_reorders_the_candidates(rt: Runtime) -> None:
    class Backwards:
        name = "backwards"

        def score(self, query: str, passages: list[str]) -> list[float]:
            return [float(i) for i in range(len(passages))]

    plain = rt.retriever.search("printer offline", top_k=20, prefer_newer=False)
    reranked = Retriever(rt.pool, rt.embedder, rt.settings.retrieval, Backwards())
    found = reranked.search("printer offline", top_k=20, prefer_newer=False)
    assert [c.id for c in found.chunks] == [c.id for c in plain.chunks][::-1]
    without = reranked.without_reranker().search("printer offline", top_k=20)
    assert without.chunks[0].id == plain.chunks[0].id


def test_similar_tickets_come_back_closest_first(rt: Runtime) -> None:
    found = rt.retriever.similar_tickets("printer shows offline", limit=5)
    assert len(found) == 5
    assert [t.similarity for t in found] == sorted((t.similarity for t in found), reverse=True)


def test_onnxruntime_does_not_report_to_microsoft() -> None:
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    code = "import os, tierzero.retrieval.embeddings; print(os.environ.get('ORT_DISABLE_TELEMETRY'))"
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "1"
