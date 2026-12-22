# Architecture

## The parts

```mermaid
flowchart TB
  subgraph Browser
    portal[Employee portal]
    console[Technician console]
  end
  subgraph api [api: FastAPI]
    rest[REST API and the web page]
  end
  subgraph worker [worker]
    jobs[Job queue: agent runs, email, deadlines, reminders, summary]
    agent[LangGraph agent]
  end
  subgraph postgres [Postgres with pgvector]
    kb[(Articles, vectors, word statistics)]
    tickets[(Tickets, jobs, outbox)]
    dir[(Mock directory, requests, audit log)]
    state[(Saved agent states)]
  end
  mail[Mailpit: local test mailbox]
  model[Language model: hosted, local or none]

  portal & console --> rest --> postgres
  jobs --> agent --> postgres
  jobs <-->|POP3, SMTP| mail
  agent -.-> model
```

There are four containers: `api`, `worker`, `postgres` and `mailpit`. The api and the worker are the same image and never talk to each other directly. Whatever has to happen next is a row in the database.

| Folder | What's in it |
|---|---|
| `tierzero/kb`, `tierzero/retrieval` | Loading and cutting up articles, embeddings, search |
| `tierzero/agent` | The graph, its nodes, tools and prompts, and the models behind one interface |
| `tierzero/safety` | Screening, redaction, untrusted text, account changes, audit log |
| `tierzero/tickets`, `tierzero/automation` | Tickets, deadlines, email, the job queue and the worker |
| `tierzero/learning` | Article drafts and the check for articles that stopped working |
| `tierzero/mockdir` | The mock directory |
| `tierzero/eval` | The evaluation and the report |
| `tierzero/api`, `web` | The API and the web page |

## The agent

```mermaid
stateDiagram-v2
  direction LR
  [*] --> intake
  intake --> screen
  screen --> classify
  screen --> route: attack
  classify --> retrieve
  retrieve --> act
  act --> tools: needs a tool
  tools --> act
  tools --> route: attack in a file
  act --> draft
  draft --> verify
  verify --> draft: once more
  verify --> route
  route --> [*]: answer, question, hand over, refuse
  route --> confirm_identity: account change
  confirm_identity --> await_approval: code is right
  await_approval --> execute: approved
  await_approval --> finalise: rejected
  execute --> finalise
  finalise --> [*]
```

| Step | What it does | Model? |
|---|---|---|
| intake | Reads the ticket, removes hidden characters, replaces passwords and phone numbers | No |
| screen | Rules and the model look for manipulation. Either can raise the alarm | Yes |
| classify | Category, priority, system | Yes |
| retrieve | Searches articles and past tickets, looks for contradictions | No |
| act, tools | Up to 8 tool calls: search again, look up the requester's account, read a Diagnose report, ask for a change, set a reminder | Yes |
| draft | Writes the reply, one sentence or step at a time, each with its source | Yes |
| verify | Code checks numbers, addresses and names against the source. Then the model checks the meaning | Yes |
| route | Decides by fixed rules: answer, ask, hand over or refuse. The model only suggests | No |
| confirm_identity, await_approval | The graph stops and is saved. It continues days later if needed, even after a restart | No |
| execute, finalise | Makes the approved change, writes the final reply | No |

The model suggests, and code decides. Whether an answer goes out depends on rules in `route`: is there a source, did the check pass, is the match close enough, is the article flagged?

### The two pauses

When a graph wakes up, it ignores the value it was woken with and reads the request's status from the database. Waking it too early, twice, or with a forged value does nothing. Before the change, a database trigger checks again: an approved, unused request, for this person, for this kind of change, with the code confirmed first.

### When the model can't be reached

Normally the ticket goes to a person. With a [shared key](DEPLOYMENT.md#one-key-for-everybody), the rule-based agent takes over, always from the beginning. It can't continue halfway: its check of a reply is made for sentences copied from articles, and would let too much through if a model wrote them.

Only errors that affect everybody count: a used-up limit, an outage, a rejected key. If the model declines a ticket, or refuses the request because of its text, a person looks at it. Otherwise, a ticket could be written so that only the weaker rules ever see it.

How much of the allowance is left isn't stored anywhere. It is counted from the runs in the database, so the worker and the web page always agree.

## A ticket's way through the system

1. The worker fetches an email every 3 seconds, or the portal sends a ticket. The ticket and the job for the agent are saved in one transaction, so there is never one without the other.
2. The worker takes the job, and the agent runs. Its state is saved after every step.
3. The reply and the email to be sent are also saved in one transaction. Another job sends the email. If the mail server is down, it tries again later.
4. If the ticket needs an account change, it waits for the code, and then for the technician.
5. The employee says it worked, or writes back. That counts for or against the articles in the answer.
6. If a technician solved it, the agent drafts an article. A technician edits and approves it, and the next search finds it.

## Search

Articles are cut at their headings, into sections of up to about 500 tokens. A question is searched in two ways:

- **Vectors** (all-MiniLM-L6-v2, on the CPU) find text that means the same: "my screen stays dark" and "monitor has no signal".
- **BM25**, calculated in SQL, finds exact words: error codes, product names, "KB-032".

Reciprocal rank fusion merges the two lists. Every hit gets 1 / (60 + its position) from each list, and the sums decide. It only uses positions, so there is no need to make two different kinds of score comparable.

Then two checks follow. If two similar articles were last reviewed a long time apart, only the newer one is kept, and the ticket shows the conflict. If even the best match is weak, the agent may only ask or hand over.

A cross-encoder can sort the first 20 hits again. It is a setting, and it's off: on the past tickets it wasn't better, and it makes each search about 30 times slower.

## Why it's built this way

**Why LangGraph?** The hard part of this project isn't calling a model, it's waiting: for a code, for an approval, across restarts. LangGraph saves the state after every step and can stop in the middle. It also makes the possible paths explicit, so tests can check each one. LangChain is only used as the connection to the models. The tools, the prompts and the search are plain Python.

**Why hybrid search?** Employees describe symptoms, and technicians use names. Vectors are good at the first and miss some of the second. On the past tickets, both together found more than either alone. On the test tickets, vectors alone were slightly ahead. [EVAL.md](EVAL.md) says why it stayed.

**Why one Postgres for everything?** An approval, the change and its audit entry have to happen together or not at all. In one database that is one transaction. Across a vector database, a queue and a ticket system it would be a project of its own. With 78 articles, speed isn't a reason for a second system either.

**Why a rule-based agent?** It's the control group for the evaluation. It also makes the demo and the tests free, and shows how much of the result comes from the structure and not from the model.

## What a real deployment would change

- **The directory** is a mock with one interface, `tierzero/mockdir/directory.py`. A real one would call Entra ID or Active Directory, with an account that can only unlock and reset. The rule in the database trigger would have to move into a small service in front of that account.
- **Tickets** would come from the existing service desk, such as ServiceNow or Jira Service Management. The agent would write its reply and its trace as a comment there.
- **Sign-in** would be the company's single sign-on, and the code would go out by SMS or push.

None of this is part of the project.
