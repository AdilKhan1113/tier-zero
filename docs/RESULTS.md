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

- Run 2026-12-22 12:52 UTC. Embedding model: all-MiniLM-L6-v2. Reranker: none.
- 78 articles in 101 chunks. Settings: chunk target 500, chunk minimum 80, overlap 50, candidates 20, top k 5, RRF k 60.
- Test: 77 held-out evaluation tickets that have a gold article. Development:
  247 past tickets, the only data used for tuning.
- Relevance threshold 0.43: on the development set it lets 78.1% of answerable tickets
  through and stops 79.3% of tickets that no article answers.
