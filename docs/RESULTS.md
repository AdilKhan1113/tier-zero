# Results

This file is written by `tierzero eval`. Don't edit it by hand: the numbers come from the JSON files in
`docs/results/`. How each number is worked out is in [EVAL.md](EVAL.md).

Every ticket behind these numbers is synthetic, and Quillhaven Freight is a fictional company. The numbers
show how the system behaves on this test set. They aren't a forecast for a real service desk.

## Retrieval

| Mode | Recall@5 (test) | MRR (test) | Recall@5 (development) | MRR (development) |
|---|---|---|---|---|
| Vector only | 94.4% | 0.839 | 89.7% | 0.804 |
| Keyword only (BM25) | 82.3% | 0.707 | 88.1% | 0.766 |
| Hybrid (RRF) | 91.3% | 0.816 | 92.9% | 0.829 |

- Run 2026-12-22 13:23 UTC. Embedding model: all-MiniLM-L6-v2. Reranker: none.
- 78 articles in 101 chunks. Settings: chunk target 500, chunk minimum 80, overlap 50, candidates 20, top k 5, RRF k 60.
- Test: 77 held-out evaluation tickets that have a gold article. Development:
  247 past tickets, the only data used for tuning.
- Relevance threshold 0.43: on the development set it lets 78.1% of answerable tickets
  through and stops 79.3% of tickets that no article answers.
- One ticket is worth 1.3 points of recall on the test set, so a gap of two or three
  points between modes could be chance. The mode in use was picked on the development set and wasn't changed
  after seeing the test numbers.

## Articles that stopped working

Replaying the 300 past tickets in order, the rule found 2 of the 2 articles that
are wrong on purpose, and flagged 0 of the 76 others that were used.

| Flagged article | Really outdated | Tickets needed | Date of the flag |
|---|---|---|---|
| KB-031 | yes | 5 | 2026-07-08 |
| KB-041 | yes | 3 | 2026-07-09 |

Two articles say little about error rates, so here is the exact chance that an article gets flagged, by how often it
really fails. Up to 30.0%, a flag is a false alarm.

| True failure rate | within 5 tickets | within 10 tickets | within 20 tickets | within 50 tickets |
|---|---|---|---|---|
| 5.0% | 0.8% | 0.8% | 0.8% | 0.8% |
| 10.0% | 3.0% | 3.2% | 3.3% | 3.3% |
| 20.0% | 11.9% | 14.1% | 15.1% | 15.6% |
| 30.0% | 25.6% | 32.7% | 38.1% | 45.6% |
| 50.0% | 59.4% | 75.9% | 88.4% | 98.6% |
| 70.0% | 87.7% | 97.4% | 99.8% | 100.0% |
| 80.0% | 95.7% | 99.7% | 100.0% | 100.0% |

- Run 2026-12-22 13:23 UTC. An article is flagged when P(failure rate > 0.3) is above
  0.9, after at least 3 tickets.
