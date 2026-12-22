# Plan

Tier Zero is an AI first-line IT support agent for **Quillhaven Freight**, a fictional company. This page is the plan written before the code: the milestones, the parts of the build spec that looked wrong, and the risks. What actually changed along the way is in [DECISIONS.md](DECISIONS.md).

## Parts of the spec I think are wrong

| # | The spec says | The problem | What I'm doing instead |
|---|---|---|---|
| 1 | Poll Mailpit over **IMAP** | Mailpit has no IMAP server. Its source has SMTP, POP3 and a REST API, and no mention of IMAP. | Poll over **POP3**, which is a real mail protocol and in Python's standard library. Messages are deduplicated by `Message-ID`, so polling is idempotent. |
| 2 | Company name "Kestrel Bay Logistics" | Several real logistics firms trade as Kestrel (Kestrel Logistics Ltd, Kestrel Liner Agencies). | **Quillhaven Freight**. A web search found no such company. All its hosts use the reserved `.example` domain. |
| 3 | 400–600 token chunks and "a small local embedding model" | They clash. all-MiniLM-L6-v2 was built for 256 tokens and its ONNX tokenizer ships with truncation set to 128, so most of a 500-token chunk is never embedded, silently. | The embedder sets its own limit and long chunks are embedded in overlapping windows, then averaged. Chunk size is measured on a development set, not assumed. |
| 4 | "Postgres full-text/BM25-style ranking" | `ts_rank` has no inverse document frequency, so "VPN" counts the same as "please". `websearch_to_tsquery` also ANDs every word, so a full ticket matches nothing. | Real BM25, computed in SQL from the same `tsvector`, with terms ORed. |
| 5 | Unsupported sentences are "removed or regenerated" | Deleting one step from a numbered procedure can make the rest wrong or unsafe. | Regenerate once. After that, only non-step sentences may be dropped. An unsupported *step* means escalate. |
| 6 | One-time code "shown in the portal" proves identity | A code shown on the same screen that asks for it proves nothing beyond the login. | The mock shows the code on a separate, clearly labelled "registered phone" panel. SAFETY.md says what a real deployment needs. |
| 7 | A "tuned" relevance threshold and a 120-case test set | Tuning on the test set would inflate every number. | Tune only on the 300 historical tickets, which include tickets with no matching article. The 120 cases are never used for tuning. |
| 8 | An LLM judge scores groundedness | A model grading its own output is a weak check. | The judge is configured separately from the agent, its prompt is published, and the human spot-check measures how far to trust it. |
| 9 | Compare a hosted and a local model | Both could be worse than something much simpler. | Add a third arm: a **rule-based baseline with no LLM**. If the model can't beat it, the model isn't earning its cost. It also lets the demo and CI run without a key. |

## Milestones

| | Milestone | Done when |
|---|---|---|
| M1 | Data and RAG | `tierzero index` is idempotent; recall@5 is in RESULTS.md |
| M2 | Agent core | Graph tests pass; `tierzero ask` prints a cited answer or an escalation with its trace |
| M3 | Safety and approvals | The first safety set is blocked; no unapproved change is possible in tests |
| M4 | Tickets and automation | An email becomes a ticket and gets a reply in Mailpit; SLA warnings fire on schedule in tests |
| M5 | Learning loop | A human-resolved ticket produces a draft, approval indexes it, simulated usage flags the outdated articles |
| M6 | UI | The Playwright test of the demo story passes |
| M7 | Evaluation, docs, deployment | A fresh clone runs with `docker compose up`; `tierzero eval --full` writes the report |

## Design in one paragraph

A ticket enters one LangGraph graph: intake → screen → classify → retrieve → act ⇄ tools → draft → verify → route. Account changes are proposals. They pause the graph twice, once for the employee's one-time code and once for a technician's approval. One Postgres database holds the vectors, tickets, directory, audit log and checkpoints, so an approval, the change it allows and its audit entry commit in one transaction. The rule "no change without an approval" is enforced by a database trigger as well as by code, so a bug or a manipulated model can't get round it.

## Risks

- **The author marks their own homework.** The articles, the tickets and the test cases are all synthetic and share one author, so the scores are optimistic compared with real tickets. RESULTS.md says so next to the numbers.
- **LLM output varies between runs.** "Reproduces the report" means within noise for the model arms and exactly for the baseline.
- **Prompt injection can't be fully prevented.** So the design limits what a successful injection could do: the agent holds no tool that changes anything.
- **Staleness has an attribution problem.** When a reply cites two articles and fails, either could be at fault. Only cited articles are counted, and a flag asks for a review rather than hiding the article.
- **Hosted runs cost money and need a key.** Every number in RESULTS.md names the model that produced it. An arm that hasn't been run says "not run".
- **Library churn.** LangChain and LangGraph versions are pinned in `uv.lock`, and API surprises are logged in DECISIONS.md.
