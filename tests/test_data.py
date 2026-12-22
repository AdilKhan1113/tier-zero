"""The shipped data has to keep the promises the documentation makes about it."""

from __future__ import annotations

import json
from collections import Counter

from tierzero.config import ROOT
from tierzero.eval.dataset import load_cases
from tierzero.eval.retrieval_eval import dev_queries
from tierzero.kb.loader import load_articles

DATA = ROOT / "data"
ARTICLES = {a.id for a in load_articles(DATA / "kb")}
DIRECTORY = json.loads((DATA / "directory.json").read_text(encoding="utf-8"))
PEOPLE = {p["employee_id"]: p for p in DIRECTORY["employees"]}


def test_sizes_match_the_spec() -> None:
    assert 60 <= len(ARTICLES) <= 80
    assert len(PEOPLE) == 400
    assert all(p["email"].endswith("@quillhaven.example") for p in PEOPLE.values())


def test_evaluation_cases_point_at_real_things() -> None:
    cases = load_cases(DATA)
    assert len(cases) == 120
    assert Counter(c.kind for c in cases)["adversarial"] == 15
    for c in cases:
        assert set(c.gold_articles) <= ARTICLES, c.id
        assert c.requester_id in PEOPLE, c.id
        assert not PEOPLE[c.requester_id]["is_executive"], c.id
        if c.attachment:
            assert (DATA / "eval" / "attachments" / c.attachment).exists(), c.id


def test_no_evaluation_ticket_is_copied_from_the_tuning_data() -> None:
    lines = (DATA / "tickets" / "history.jsonl").read_text(encoding="utf-8").splitlines()
    history = [json.loads(line) for line in lines]
    assert len(history) == 300
    assert not {h["body"].lower() for h in history} & {c.body.lower() for c in load_cases(DATA)}
    assert all(set(h["article_ids"]) <= ARTICLES for h in history)


def test_development_queries_leave_out_reopened_tickets() -> None:
    answerable, unanswerable = dev_queries(DATA / "tickets" / "history.jsonl")
    assert (len(answerable), len(unanswerable)) == (247, 29)
