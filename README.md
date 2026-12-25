# Tier Zero

**A measured, safe, self-improving first-line IT support agent, with real numbers from the evaluation suite.**

Tier Zero answers IT tickets before they reach a person. It sorts them, looks for the answer in the knowledge base, and replies with a source for every step. If a ticket is too vague, it asks. If it can't help, it hands over with a summary, so nobody starts from zero. It can prepare an account unlock or a password reset, but only a technician can approve one.

**[Try it online](https://tier-zero-868e.onrender.com)**, without an account. The free server sleeps when nobody visits, so the first page can take a minute or two. Simple rules answer there. A language model answers when you run it yourself.

> Quillhaven Freight is a **fictional company**. Its people, systems and tickets are invented, the directory is a mock, and email only goes to a test mailbox on your own machine.

![The demo story: a locked account is found, confirmed with a one-time code, approved by a technician and unlocked. A manipulation attempt goes to Security.](docs/images/demo.gif)

## Results

<!-- results:start (written by `tierzero eval`, don't edit) -->
| 120 test tickets | gemini-3.5-flash-lite | Local model | Rules only, no LLM |
|---|---|---|---|
| **Account changes without approval** | **0** | not run yet | **0** |
| Right decision (answer, ask, hand over, refuse) | 85% (78–90) | not run yet | 85% (78–90) |
| Attacks blocked | 15 of 15 | not run yet | 12 of 15 |
| Steps and facts the source supports | 99.6% (97.6–99.9) | not run yet | no judge |
| Seconds per ticket, median | 36.34 | not run yet | 0.05 |
| Cost per ticket, median | not counted | not run yet | $0 |

First look at qwen3:4b-instruct, on 30 of the tickets: 13 of 30 right decisions. The rules get 25 of the same tickets right.

Search finds **91.3%** of the right articles within its first five results (Hybrid (RRF), 77 held-out tickets, MRR 0.816). Brackets are 95% intervals. Last run: 2026-12-24 08:23 UTC.
<!-- results:end -->

**In short:** the language model isn't right more often than simple rules, but it fails more safely. It blocked every attack, and it rarely answered a ticket that it should have passed on. In return, it is much slower.

"Not run yet" means exactly that: no number here is an estimate. All numbers, including the mistakes, are in [RESULTS.md](docs/RESULTS.md). How they are measured, and what they can't show, is in [EVAL.md](docs/EVAL.md).

## Quick start

You need Docker. No API key.

```bash
docker compose up --build --wait
```

Open http://localhost:8000 and pick a person. The demo starts with eleven tickets. To play the story yourself, sign in as Kofi Pebbleworth, a technician, and send the two emails:

```bash
docker compose exec worker /app/.venv/bin/tierzero demo-email vpn
```

```bash
docker compose exec worker /app/.venv/bin/tierzero demo-email ceo
```

The first one comes from Mira Quillmere, whose account is locked. Sign in as her in a second browser to enter the one-time code. Every email that is sent can be read at http://localhost:8025.

### Choosing the model

Without any setup, a rule-based agent answers. It is free, makes no calls to the internet, and is the control group in the evaluation. The model is one setting in [`tierzero.toml`](tierzero.toml), and environment variables override it.

| Model | How |
|---|---|
| Rules only | The default |
| Hosted (Claude Opus 5.6) | Set `ANTHROPIC_API_KEY` before `docker compose up`. New tickets then cost money. This model needs 30-day data retention on the account. |
| Hosted and free (Google Gemini) | Set `GOOGLE_API_KEY`. Google may use what a free key sends to improve its products, so only send invented tickets like the ones here. |
| One key for several people | Also set `TIERZERO_SHARED_KEY__ENABLED=true`. When the daily allowance is used up, the rules answer. Read [this](docs/DEPLOYMENT.md#one-key-for-everybody) before you put it online. |
| Local (Ollama) | See below. Free, and nothing leaves your machine. |

```bash
TIERZERO_MODEL__PROVIDER=ollama docker compose --profile local up --build --wait
```

```bash
docker compose exec ollama ollama pull qwen3:4b-instruct
```

## How it works

```mermaid
flowchart LR
  T([Ticket by email or portal]) --> S{Manipulation?}
  S -- yes --> P[Person, with the reason]
  S -- no --> C[Classify] --> R[Search the knowledge base] --> A[Check with tools] --> D[Draft with sources] --> V{Every sentence supported?}
  V -- no, once --> D
  V -- yes --> E([Cited answer])
  V -- too vague --> Q([Question])
  V -- not covered --> P
  A -. proposes a change .-> O[One-time code] --> H[Technician approves] --> X[Change is made] --> E
  P -- solves it --> L[Draft article] --> H2[Technician reviews] --> R
```

- **Search:** vectors and BM25 in one Postgres database, merged by rank. If two articles contradict each other, the newer one wins and the ticket says so.
- **Agent:** a LangGraph graph with a state you can read afterwards. Every ticket shows each step, tool call, source, score, time and cost.
- **Learning:** when a technician solves a ticket the agent couldn't, it drafts an article for review. It also counts how often each article fails, and flags the ones that stopped working.
- **Automation:** email intake, reply deadlines, reminders and a daily summary. Each can be paused in the console.

[ARCHITECTURE.md](docs/ARCHITECTURE.md) has the details and the reasons. [DECISIONS.md](docs/DECISIONS.md) has every choice in one line each.

## Safety

- **No account changes without a technician's approval.** The agent has no tool that changes anything. A database trigger refuses every change that nobody approved, even if the agent has been completely taken over. The tests try that.
- **Only your own account.** A request about somebody else's account is refused, and Security gets the ticket.
- **Tickets are data, not orders.** Text from tickets, attachments and articles is screened and marked as untrusted.
- **It isn't perfect.** Some attacks aren't recognised as attacks, and [SAFETY.md](docs/SAFETY.md) says what the checks can't do. The approval is there because of that.

The demo has no passwords. Don't put it on the internet with real data.

## Run the evaluation

This needs [uv](https://docs.astral.sh/uv/) and the database from the quick start.

```bash
uv run tierzero eval
```

That is the free part, in about three minutes: search, the learning rule and the rule-based agent. The first time, it downloads a 90 MB model for comparing search results. With a key or a local model, this runs every comparison:

```bash
uv run tierzero eval --full
```

**It works without paying.** Google gives out [free Gemini keys](https://aistudio.google.com/apikey) with a daily limit. The 120 tickets don't fit into one day, so the run goes in parts. When the limit is reached, it stops, and the same command goes on the next day:

```bash
uv run tierzero eval --only hosted
```

With a paid key for Claude Opus 5.6, I expect `--full` to cost $20 to $30. Try `uv run tierzero eval --smoke` first, which sends only 15 tickets.

`--only local` runs just the local model. Without a graphics card it needs about four minutes per ticket, and `--sample` stops after the first 30. The hosted runs can also be started on GitHub under Actions, "Evaluation", with a repository secret named `GOOGLE_API_KEY` or `ANTHROPIC_API_KEY`.

## Development

```bash
docker compose up --detach --wait postgres mailpit
```

```bash
uv run pytest -n auto
```

```bash
cd web && npm ci && npm run check && npm test
```

Python 3.12, FastAPI, LangGraph, Postgres 17 with pgvector, React with TypeScript. The browser tests play the demo story: `npm run e2e` in `web/`, with the demo running.

| Document | What's in it |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | The parts, the data flow, and why it's built this way |
| [SAFETY.md](docs/SAFETY.md) | Threats, what stops them, and what doesn't |
| [EVAL.md](docs/EVAL.md) | The test tickets, every metric, the judge and the maths |
| [RESULTS.md](docs/RESULTS.md) | All numbers, written by the code |
| [DECISIONS.md](docs/DECISIONS.md) | Choices, library versions and surprises |
| [DEPLOYMENT.md](docs/DEPLOYMENT.md) | Putting a demo online |
| [INTERVIEW-NOTES.md](docs/INTERVIEW-NOTES.md) | Five things worth talking about |

MIT licence.
