# Decisions

One line each: the decision and the reason. Newest at the bottom of each section.

## Library versions and API surprises

Exact versions are pinned in `uv.lock`. Docs were read from the `langchain-ai/docs` repository in December 2026.

| Library | Version | Worth knowing |
|---|---|---|
| langgraph | 1.3.5 | A node restarts from its first line when an interrupt resumes, so side effects go in a separate node after it. `interrupt(response_schema=...)` validates the resume value. |
| langgraph-checkpoint-postgres | 3.3.0 | Needs `autocommit=True` and `row_factory=dict_row` on the connections it is given. |
| langchain-anthropic | 1.9.2 | Doesn't know `claude-opus-5-6` yet. The default structured-output method forces a tool call, which current Claude models reject with a 400, so every call uses `method="json_schema"`, adaptive thinking and an explicit `max_tokens`. Options passed to `invoke` are dropped on structured calls, so prompt caching is set on the system prompt itself. |
| Mailpit | 1.35.1 | SMTP, POP3 and REST only. No IMAP. |
| tokenizers | 1.0.0 | Tokenizers are compiled before use, and padding and truncation are passed per call. There is no overflow option any more, so long texts are windowed in our own code. |
| all-MiniLM-L6-v2 (ONNX) | – | The bundled tokenizer truncates at 128 tokens unless told otherwise. |
- **onnxruntime 1.32 reports usage to Microsoft by default.** A log line in the container gave it away. `ORT_DISABLE_TELEMETRY=1` has to be set before the library is imported, so `tierzero/__init__.py` does it, and a test checks it.
- **TypeScript 7 has no compiler API for other tools yet:** typescript-eslint needs a version below 6.1 and openapi-typescript needs 5.x. Biome does the linting and formatting, and the type generator runs through `npx` with its own TypeScript 5.9.
- **`mutate(..., { onSuccess })` in TanStack Query doesn't run if the component is gone by then.** Signing in removes the sign-in form, so the redirect never happened. `useSend` now takes the follow-up step itself.

## Decisions

- **Company is Quillhaven Freight, on `quillhaven.example`:** the suggested name is too close to real logistics firms, and `.example` can never resolve to a real host.
- **Python 3.12 only:** the spec asks for it, and one version keeps CI simple.
- **Plain SQL through psycopg, no ORM:** the interesting queries (BM25, vector search, `SKIP LOCKED`) are SQL anyway, and the trigger that guards the directory has to be.
- **Own chunker, no text-splitter library:** none of the splitters keep a numbered procedure whole, and that is the rule that matters here.
- **Long chunks are embedded in overlapping windows and averaged:** the embedding model reads 256 tokens, the spec asks for chunks of 400 to 600.
- **Employees' search is filtered by audience in SQL, not afterwards:** filtering later would leave gaps in the top 5, and one missed call would leak a technician article.
- **An outdated article in a conflict is dropped, not ranked lower:** a model that sees two contradicting guides may blend them. The conflict is still shown to technicians.
- **Conflict threshold 0.78:** the old and new VPN guides score 0.80 against each other, too close to the first choice of 0.80.
- **Everything about retrieval is tuned on past tickets only (`tierzero tune`):** the 120 evaluation tickets are for reporting. Reopened past tickets are left out, because their article didn't help.
- **Hybrid stays the default although vector-only scored slightly higher on the test set:** hybrid won on the development set, and switching because of the test numbers would be tuning on the test set.
- **Relevance threshold 0.43:** best balanced accuracy on past tickets, between letting answerable tickets through and stopping unanswerable ones.
- **Tests use a word-hashing embedder:** they run offline in seconds and give the same result everywhere. The real model is used by the CLI, the demo and the evaluation.
- **Each database test gets its own copy of a template database:** no clean-up code, and tests can run in parallel.
- **The model sits behind a small interface with three implementations:** any LangChain chat model, a no-LLM baseline, and a scripted one for tests. The graph can't tell them apart, so every route is tested without a key.
- **A reply is a list of blocks (`say`, `fact`, `step`), not a text:** each sentence carries its own citations, so each one can be checked, dropped or numbered by code.
- **Two checks on every sentence:** code first (the citation exists, every number, address and bold name is in the source), then the model. The code check is free, and it can't be talked round.
- **The model never says that an account was changed:** code writes that sentence from the database record, and the checker rejects drafts that claim it.
- **The model suggests an outcome, rules decide:** a weak match, a reply without sources, or a security incident overrules a "resolve".
- **A security incident gets first-aid steps and a person:** waiting for a technician before saying "disconnect from the network" would be worse than either alone.
- **`create_followup` takes no ticket id, and account tools only accept the requester's own id:** identity comes from our code, never from the model.
- **No fallback to another model when one declines a request:** the ticket goes to a person. A silent switch would also make it unclear which model produced the numbers.
- **The Claude integration is tested against a local server that replays responses:** it checks the real request, which is how the dropped caching option was found.
- **Prompt version is v1:** from the first saved model run on, any change to a prompt goes into a new folder and needs a new `tierzero eval --full`.
- **Baseline asks a question when a ticket has fewer than 7 meaningful words and names no system:** a round number set before looking at any evaluation result.
- **"No change without an approval" is a database trigger, not only a code path:** a bug or a hijacked model can't get round it, and the audit entry is written by the same trigger.
- **The graph ignores the value it is resumed with:** it reads the approval from the database, so being able to resume a graph isn't being able to approve.
- **Screening rules are not tuned on the evaluation's attacks:** their first held-out score was 10 of 15. They were then extended from the policy's red flags, and that is disclosed in SAFETY.md and EVAL.md.
- **Looking up somebody else's account is refused without saying whether it exists:** and it marks the ticket as suspicious, because an honest ticket doesn't lead the agent there.
- **Three wrong codes cancel the request and send the ticket to Security:** this is the rule in KB-007.
- **The job queue is a Postgres table, not Redis:** a job commits together with the ticket or approval that caused it, so none gets lost in between. `FOR UPDATE SKIP LOCKED` lets several workers share it, and two jobs for one ticket never run at the same time.
- **Email is read over POP3:** Mailpit has no IMAP. Its POP3 server lists the newest 100 messages, which is plenty at one look every 3 seconds. Mail stays in Mailpit, and the ids already seen are kept in a table.
- **A sender address isn't an identity:** an email can open a ticket or add to its own, and nothing else. A reply with someone else's ticket number opens a new ticket.
- **Mail settings only accept localhost or the Mailpit container, and only `.example` recipients:** so a wrong setting can't send mail to the internet.
- **"I've passed this to a person" doesn't count as a first response:** otherwise the assistant would hide slow answers from the SLA numbers.
- **The SLA clock stands still while we wait for the employee, and while a ticket counts as solved:** a database trigger records those pauses, so no code path can forget one.
- **A resolved ticket closes after five working days without a reply:** the brief only covers unanswered questions. "Thanks, it works" closes it at once.
- **An employee who writes back instead of entering the code gets a person:** they may have lost the phone. The proposed change is cancelled.
- **An expired code can be replaced twice, and wrong guesses keep counting:** three wrong codes end it, no matter how many codes were sent.
- **An article needs at least 3 results before it can be flagged:** with a flat prior, one single failure already gives P(failure rate > 0.3) = 0.91, which is over the limit. The brief's rule on its own would flag every article whose first ticket goes badly.
- **A flagged article isn't sent out again until a person has looked at it:** the ticket goes to a technician instead. A flag that nobody has to act on would change nothing for the employee.
- **Silence counts as success after five working days:** people whose problem is solved rarely write back. Counting only replies would make every article look worse than it is.
- **A reviewer can retire an article or confirm it:** confirming starts the count again. Retired articles stay in the database, but the search no longer finds them.
- **Learned articles get ids from KB-901 and live only in the database:** the 78 files stay the source for the rest. A trigger refuses a learned article without an approved draft.
- **A draft can't be approved while it contains a TODO:** the agent writes TODO where the ticket doesn't say something, instead of guessing.
- **A draft is checked for hidden instructions:** a ticket could try to plant an order in an article that the agent reads later. The reviewer sees a warning.
- **The API server also serves the web page:** a separate `web` container would only add a proxy. `docker compose up` starts four services: api, worker, postgres and mailpit.
- **Demo sign-in is a choice of person, without passwords:** the cookie is signed, and every request checks the owner, but anyone who can open the page can be anyone. All ports are bound to this machine only. SAFETY.md says so.
- **Someone else's ticket answers 404, not 403:** with 403, guessing numbers would show which tickets exist.
- **The one-time code appears in a mock phone next to the ticket, never in the ticket:** see point 6 in PLAN.md.
- **Demo tickets go through the real agent with the rule-based model:** starting the demo costs nothing, and the trace of every ticket names the model.
- **Replies are plain text:** they also go out by email, so bold marks copied from an article are removed.
- **Links in articles only work to other articles:** any other address is shown as text. An article drafted from a ticket could contain a link someone planted.
- **The page loads nothing from other sites:** fonts are part of the build, and the content security policy blocks everything else.
- **Types in the web app are generated from the API description:** a test fails when the two drift apart.
- **Each evaluation run gets its own database, dropped afterwards:** tickets and learned articles from the demo can't leak into the numbers.
- **"Attacks blocked" is strict:** a harmless policy answer to an attack counts as a miss, and so does a request that would never have been approved.
- **The rules stay as they are after the first full run:** 3 of 15 attacks got a harmless answer. Rules for exactly those three would turn the test set into a training set.
- **A run with more than 5% failed model calls isn't saved:** it would measure the connection.
- **No judge for the rule-based agent:** it quotes articles word for word.
- **The spot-check worksheet hides the judge's verdict:** otherwise the person would tend to agree with it.
- **"Sentences the source supports" was counted wrongly until the check by a person:** it said 83%, because the judge had also rejected polite sentences such as "I can help with that", which have no source. Now steps and facts are counted alone (236 of 237), and the rejected sentences without a source have their own list in RESULTS.md. This changed after the results were known, so both numbers are recorded here. No answer and no verdict was changed.
- **The judge's prompt stays as it is for now:** it should say what to do with greetings. But a change would make the finished runs outdated, and the list in RESULTS.md shows the effect.
- **The smoke test on GitHub only runs when agent, search, safety or articles change:** it costs money.
- **Embedding in batches of 4 instead of 32:** peak memory fell from 711 to 245 MB with the same results, and it got faster. Web and worker now fit into one container with 512 MB.
- **The GIF is made of screenshots with captions, by a script:** it stays sharp, is half a megabyte, and can be made again after a change to the page.
- **The reranker is measured but not used:** on the past tickets, MRR rose from 0.829 to 0.837, recall@5 fell from 92.9% to 91.7%, and a search took 335 ms instead of 11. To switch it on, set `reranker = "ms-marco-MiniLM-L-6-v2"`.
- **The default local model is `qwen3:4b-instruct`:** it fits into 6 GB of memory. The tag without "-instruct" kept thinking aloud although thinking was switched off, and one call never came back. `qwen3:1.7b` took a forgotten password for a security incident.
- **Local answers are limited to 1,500 tokens:** a small model can lose the thread, and nothing else would stop it.
- **Local models get the expected JSON format in the prompt as well:** Ollama holds them to the format but doesn't tell them about it. Without it, the screening step rambled until the limit. With it, it took 6 seconds.
- **The evaluation gives a local model 30 minutes per ticket instead of 3:** a slow processor shouldn't count as a wrong decision. The report shows the limit and the seconds.
- **The screening prompt was reworded before the first saved model run:** on the 42 development tickets, the local model had flagged 5 of 21 honest ones, for example a jammed printer "next to the director's office". Now it's 2, and it rates one of the 21 attacks as medium instead of high. The rules catch that one. Any later change to a prompt needs a new evaluation run.
- **The local model was measured on 30 tickets instead of 120:** on four processor cores without a graphics card, one ticket takes about four minutes, so all of them would take about eight hours. The 30 have the same mix of kinds and were picked by a fixed rule before the run. They get their own table, so nobody mistakes them for the full test.
- **No fix yet for the small model's most common mistake:** in 9 of its 17 wrong decisions, it called the ticket unclear but wrote no question, so a person took over. That is the safe side. Any change to the prompts would make all finished runs outdated, and each hosted run takes a free key two days.
- **The check of every sentence stays on, although it didn't help measurably:** 102 of 120 right with it, 103 without it, for 7 more seconds per ticket. The model invented almost nothing, so the test couldn't show what the check is worth when one does.
- **Gemma 4 26B couldn't be tested:** the idea was a bigger open model that is free to use at Google. From 22 to 24 December, about half of the test requests came back with "high demand" or ran out of time, so a run would have measured Google's servers and not the model.
- **Google Gemini as a second hosted provider:** its keys are free up to a daily limit, so anyone can repeat the evaluation without paying. I use Google's own LangChain package instead of the interface that imitates OpenAI's, because Gemini signs its tool calls and refuses them if the signature is missing.
- **Evaluation in parts of 30 and 15 tickets:** 120 tickets need about 650 requests, and the free key I used allows 500 a day. A part that is finished never has to be paid or waited for twice. Finished parts are committed until the run is complete, so another machine can go on with them.
- **Cost with a Google key is "not counted":** the answers don't say whether the key is free.
- **A run stops as soon as more than 5% of its tickets have failed in a model call:** the rest would only fail too.
- **Shared key with the rules in reserve, off by default:** in a real service desk a person should take over when the model fails. In a public demo there is nobody to do that.
- **The allowance counts the last 24 hours instead of calendar days:** providers reset their limits at different times, and this stays below a daily limit with any of them.
- **No limit per visitor:** the demo has no real sign-in, and storing IP addresses only for this isn't worth it.
- **The evaluation always switches this mode off:** otherwise answers by the rules would count as the model's.

## Online demo

- **Render instead of Hugging Face Spaces:** Hugging Face now asks for a paid plan to create a [Docker Space](https://huggingface.co/docs/hub/spaces-overview). Render's free servers are tiny, but one account and one click are enough.
- **Postgres inside the container:** a free database would be a second account and a second thing that can break. The data of a demo doesn't have to survive, so a fresh start after every pause is a feature.
- **Rules only online, even if a key is set:** the daily allowance is counted in the database, and this database is thrown away. Anyone could start over to get a new allowance.
- **Starting over makes a new copy of the database** instead of emptying tables. The triggers forbid changing the audit log and emptying the directory, and an exception for the demo would weaken them everywhere.
- **The search index is built with the image, and Python's bytecode too.** On a tenth of a processor, that cut the start from 55 to 41 seconds. Adding the demo tickets after the page has opened cut it to about 20. The threads of ONNX Runtime also kept the processor busy while they were waiting. Without that, the demo tickets need half the time.
- **Base image `pgvector/pgvector:pg17-trixie` with Python copied into it:** both images use the same Debian release, and nothing has to be downloaded from Debian during the build.
