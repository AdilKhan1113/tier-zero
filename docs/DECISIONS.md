# Decisions

One line each: the decision and the reason. Newest at the bottom of each section.

## Library versions and API surprises

Exact versions are pinned in `uv.lock`. Docs were read from the `langchain-ai/docs` repository in December 2026.

| Library | Version | Worth knowing |
|---|---|---|
| langgraph | 1.3.5 | A node restarts from its first line when an interrupt resumes, so side effects go in a separate node after it. `interrupt(response_schema=...)` validates the resume value. |
| langgraph-checkpoint-postgres | 3.3.0 | Needs `autocommit=True` and `row_factory=dict_row` on the connections it is given. |
| langchain-anthropic | 1.9.2 | Doesn't know `claude-opus-5-6` yet. The default structured-output method forces a tool call, which current Claude models reject with a 400, so every call uses `method="json_schema"`, adaptive thinking and an explicit `max_tokens`. |
| Mailpit | 1.35.1 | SMTP, POP3 and REST only. No IMAP. |
| tokenizers | 1.0.0 | Tokenizers are compiled before use, and padding and truncation are passed per call. There is no overflow option any more, so long texts are windowed in our own code. |
| all-MiniLM-L6-v2 (ONNX) | – | The bundled tokenizer truncates at 128 tokens unless told otherwise. |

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
