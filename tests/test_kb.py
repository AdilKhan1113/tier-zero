from __future__ import annotations

import re
from datetime import date
from itertools import pairwise

import pytest

from tierzero.config import ROOT, ChunkingSettings
from tierzero.kb.chunking import chunk_article, count_tokens, split_sections
from tierzero.kb.indexer import index_articles
from tierzero.kb.loader import load_articles, parse_article
from tierzero.kb.models import Article
from tierzero.runtime import Runtime

CFG = ChunkingSettings(target_tokens=60, min_tokens=8, overlap_tokens=12)


def article(body: str, **changes: object) -> Article:
    fields: dict[str, object] = {
        "id": "KB-900",
        "title": "Test",
        "category": "network",
        "systems": ["VPN"],
        "last_reviewed": date(2026, 1, 1),
        "owner_team": "Service Desk",
        "audience": "employee",
        "body": body,
    }
    return Article.model_validate(fields | changes)


def test_sections_follow_headings_and_keep_the_path() -> None:
    sections = split_sections("Intro.\n\n# A\n\nOne.\n\n## B\n\nTwo.\n\n# C\n\nThree.")
    assert [s.path for s in sections] == [[], ["A"], ["A", "B"], ["C"]]


def test_a_hash_inside_a_code_block_is_not_a_heading() -> None:
    assert len(split_sections("# A\n\n```\n# comment\n```")) == 1


def test_a_procedure_that_fits_is_never_split() -> None:
    steps = "\n".join(f"{i}. Do thing number {i}." for i in range(1, 8))
    body = f"## Fix\n\n{'Some words here. ' * 8}\n\n{steps}"
    holding = [c for c in chunk_article(article(body), CFG) if "1. Do thing" in c.text]
    assert len(holding) == 1
    assert "7. Do thing number 7." in holding[0].text


def test_a_procedure_longer_than_a_chunk_splits_only_between_steps() -> None:
    steps = "\n".join(f"{i}. Open panel {i} and\n   press the button marked {i}." for i in range(1, 20))
    chunks = chunk_article(article(f"## Fix\n\n{steps}"), CFG)
    assert len(chunks) > 1
    for i in range(1, 20):
        owner = [c for c in chunks if f"{i}. Open panel {i} and" in c.text]
        assert len(owner) == 1
        assert f"button marked {i}." in owner[0].text


def test_short_prose_is_carried_over_as_overlap() -> None:
    body = "## A\n\n" + "\n\n".join(f"Paragraph {i} has a few words in it." for i in range(14))
    chunks = chunk_article(article(body), CFG)
    for before, after in pairwise(chunks):
        assert before.text.split("\n\n")[-1] in after.text


def test_small_sections_are_merged_and_nothing_is_lost() -> None:
    body = "## A\n\nTiny.\n\n## B\n\nAlso tiny but with a few more words in it."
    chunks = chunk_article(article(body), CFG)
    assert len(chunks) == 1
    assert "## A" in chunks[0].text and "## B" in chunks[0].text


def test_every_real_article_survives_chunking_whole() -> None:
    cfg = ChunkingSettings()
    for a in load_articles(ROOT / "data" / "kb"):
        chunks = chunk_article(a, cfg)
        text = "\n".join(c.text for c in chunks)
        words = set(re.findall(r"\w+", a.body))
        assert words <= set(re.findall(r"\w+", text)), a.id
        assert all(count_tokens(c.text) <= cfg.target_tokens * 1.1 for c in chunks), a.id


def test_loader_strips_the_fiction_note_but_every_file_has_it() -> None:
    for path in (ROOT / "data" / "kb").glob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert "Quillhaven Freight is a fictional company." in text, path.name
        assert "fictional company" not in parse_article(text).body, path.name


def test_loader_rejects_a_file_without_front_matter() -> None:
    with pytest.raises(ValueError, match="front matter"):
        parse_article("# Just a title")


def test_loader_names_the_file_with_a_duplicate_id(tmp_path_factory: pytest.TempPathFactory) -> None:
    folder = tmp_path_factory.mktemp("kb")
    source = next((ROOT / "data" / "kb").glob("*.md")).read_text(encoding="utf-8")
    (folder / "a.md").write_text(source)
    (folder / "b.md").write_text(source)
    with pytest.raises(ValueError, match=r"b\.md: duplicate id"):
        load_articles(folder)


def test_indexing_twice_embeds_nothing_new(rt: Runtime) -> None:
    again = rt.index()
    assert (again.articles_changed, again.chunks_embedded, again.tickets_embedded) == (0, 0, 0)
    assert (again.articles, again.tickets) == (78, 300)


def test_only_the_changed_article_is_embedded_again(rt: Runtime) -> None:
    articles = load_articles(rt.settings.data_dir / "kb")
    articles[0] = articles[0].model_copy(update={"body": "## New\n\nA completely different text."})
    report = index_articles(rt.pool, rt.embedder, rt.settings.chunking, articles)
    assert (report.articles_changed, report.chunks_embedded) == (1, 1)
    with rt.pool.connection() as conn:
        row = conn.execute("SELECT count(*) AS n FROM kb_chunks WHERE article_id = %s", (articles[0].id,))
        assert row.fetchone() == {"n": 1}


def test_pruning_removes_deleted_files_but_keeps_learned_articles(rt: Runtime) -> None:
    learned = article("## Badge printing\n\nUse the new queue.", id="KB-901")
    with rt.pool.connection() as conn:  # the approval that every learned article needs
        conn.execute(
            "INSERT INTO tickets (id, contact_email, channel, subject, body) VALUES (1, 'a', 'cli', 's', 'b')"
        )
        conn.execute(
            "INSERT INTO kb_drafts (ticket_id, status, draft, final, model, article_id, decided_by, decided_at) "
            "VALUES (1, 'approved', '{}', '{}', 'm', 'KB-901', 'QF0006', now())"
        )
    index_articles(rt.pool, rt.embedder, rt.settings.chunking, [learned], source="learned", prune=False)
    articles = load_articles(rt.settings.data_dir / "kb")
    report = index_articles(rt.pool, rt.embedder, rt.settings.chunking, articles[1:])
    assert report.articles_removed == 1
    with rt.pool.connection() as conn:
        ids = {r["id"] for r in conn.execute("SELECT id FROM kb_articles")}
    assert "KB-901" in ids
    assert articles[0].id not in ids
