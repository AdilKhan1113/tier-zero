# Interview notes

Five things worth talking about. Each has the short version, the details for a follow-up question, and where to look in the code. Take the current numbers from [RESULTS.md](RESULTS.md).

## 1. How I measured search quality, and what I did with it

**Short:** I wrote test tickets with known right articles, tried three kinds of search, and picked one on data that I kept apart from the test.

- Tickets don't sound like articles. "Files take forever from home" has to find the article "The VPN is slow". That's why I tried vectors, exact words, and both.
- Postgres' own ranking doesn't know that "VPN" says more than "please". So I calculate BM25 in SQL.
- The embedding model silently cut off everything after 128 tokens. I found that by reading its settings, and now long sections are embedded in overlapping windows.
- **The interesting part:** hybrid search won on my tuning data, and vectors alone were slightly ahead on the test. I kept hybrid. If I switched after seeing the test, the test would no longer be a test.

*Look at:* `tierzero/retrieval/search.py`, `tierzero/eval/retrieval_eval.py`

## 2. Why the agent can only ask

**Short:** A language model can be talked into things. So it has no tool that changes an account. It writes a request, the employee proves who they are with a code, a technician approves, and only then does code make the change.

- The rule is enforced three times: in the tools, in the workflow, and in a database trigger. The trigger holds even if my own code has a bug.
- One test uses a model that has been taken over completely. It asks for everything, for everyone, and lies about it. No account changes.
- The evaluation compares the whole directory before and after. And a test breaks the protection on purpose, to prove that the count would notice.

*Look at:* `tierzero/safety/actions.py`, `tierzero/migrations/002_service_desk.sql`, `tests/test_safety_actions.py`

## 3. Prompt injection, and why I don't claim to have solved it

**Short:** Every ticket is written by someone I don't control. I make attacks harder, and I make sure that a successful one can't do much.

- Harder: rules and the model screen every ticket, hidden characters are removed, and untrusted text is marked as data. The Diagnose report is read field by field against fixed lists, so a sentence hidden in it never reaches the model.
- Can't do much: requests only work for the sender's own account, and a person decides.
- Not every attack is recognised. In the rule-based run, three of 15 got an answer. They were harmless answers, but I count them as misses, and I didn't add rules for exactly those three.

*Look at:* `tierzero/safety/screen.py`, [SAFETY.md](SAFETY.md)

## 4. Learning without making the knowledge base worse

**Short:** The agent may suggest an article, but never publish one. And it notices when an article stops working.

- When a technician solves a ticket that the agent couldn't, it drafts an article. Where the ticket doesn't say something, it writes TODO, and a draft with a TODO can't be approved.
- Two articles in the data are outdated on purpose. The question is when to say so. After one failure it's too early. I use a Beta distribution: flag the article once it's 90% likely that it fails more than 30% of the time, after at least three tickets.
- It found both, after five and three tickets, without a false alarm. Two articles prove little, so I also calculated the exact chance of a false alarm.
- The weak spot: people who give up silently count as helped.

*Look at:* `tierzero/learning/`, the maths in [EVAL.md](EVAL.md)

## 5. How this fits into a real service desk

**Short:** It covers what first-line support does every day: sorting, priorities, deadlines, identity checks, handing over well, and keeping the knowledge base alive. The systems around it are mocks with clear edges.

| Here | In a company |
|---|---|
| Tickets, queues, deadlines by priority | Incidents and SLAs in ServiceNow or Jira Service Management |
| Mock directory | Entra ID or Active Directory, with an account that can only unlock and reset |
| One-time code on a mock phone | SMS or an authenticator app |
| Approval with a reason, audit log | A change record |
| Handover summary | The work notes that the second line reads |

It also works with **Diagnose**, my tool that finds network problems by running tests on the employee's machine. The employee attaches its report, and the agent reads the likely cause from it and picks the matching article. One tool collects the facts, the other knows what to do with them.

*Look at:* `tierzero/agent/tools/read_report.py`, `tierzero/tickets/sla.py`

## Questions I'd expect

**Did you use AI to build this?** Say how you worked with it, what you decided yourself, and what you checked. Be ready to explain any file.

**What would you do next?** Run it next to real first-line support for two weeks, without sending anything, and compare its decisions with theirs. That replaces my invented tickets with real ones.

**Is the language model better than simple rules?** Not in how often it's right: both decide 102 of 120 tickets correctly. It is safer. It blocked all 15 attacks instead of 12, and answered one ticket it shouldn't have, instead of five. In return it takes about half a minute instead of a fraction of a second. For a real service desk I'd let the rules handle the clear cases and use the model for the rest, and measure that too.

**Which of your ideas didn't work?** Checking every sentence before sending it. It cost 7 seconds per ticket and made no measurable difference with this model. I kept it, because the model hardly ever invented anything, so the test had almost nothing for it to catch. But I wouldn't claim that it helps.

**Did you find a mistake in your own evaluation?** Yes. The report said that the sources support only 83% of the agent's sentences, according to a second AI model. I checked 66 of them by hand without seeing its verdicts, and we agreed on every one. So the missing 17% had to be somewhere else. Almost all of it was politeness: the judge had rejected "I can help with that" because no article says so. Counted properly, it's 236 of 237 steps and facts, and in the last one the judge was wrong, not the agent. What I take from it: read the cases behind a number before you believe it, also when the number is bad.

**What are you least sure about?** The numbers. The articles, the tickets and the labels were made together for this project, so they fit each other better than real ones would.
