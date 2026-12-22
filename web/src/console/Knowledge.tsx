import { CircleAlert, FilePlus2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { type Schemas, useApi, useSend } from "../api/client";
import { ago, category, formatDay, percent, token } from "../components/format";
import { Loaded, Problem, useTitle } from "../components/Page";
import { Badge } from "../components/Status";

type Page = Schemas["Knowledge"];
type Article = Schemas["ArticleRow"];

export function Knowledge() {
  useTitle("Knowledge");
  const query = useApi<Page>("/console/knowledge", 5000);
  return (
    <main id="main" className="page">
      <h1>Knowledge</h1>
      <Loaded query={query}>
        {(page) => {
          const flagged = page.articles.filter((a) => a.flagged);
          const drafts = page.drafts.filter((d) => d.status === "pending");
          return (
            <>
              <section className="stack" aria-labelledby="failing">
                <div className="stack tight">
                  <h2 id="failing">Articles that keep failing</h2>
                  <p className="muted prose">
                    An article is flagged when it's at least {percent(page.certainty)} certain that it fails
                    more than {percent(page.failure_limit)} of the time, after {page.min_outcomes} results or
                    more. Until someone has looked at it, tickets that rely on it go to a technician.
                  </p>
                </div>
                {flagged.length === 0 && <p>No article is flagged right now.</p>}
                {flagged.map((a) => (
                  <Flagged key={a.id} article={a} limit={page.failure_limit} />
                ))}
              </section>
              <section className="stack" aria-labelledby="drafts">
                <div className="stack tight">
                  <h2 id="drafts">New articles to review</h2>
                  <p className="muted prose">
                    The agent wrote these from tickets that a technician solved. They're used only after you
                    approve them.
                  </p>
                </div>
                {drafts.length === 0 && <p>There is nothing to review.</p>}
                {drafts.map((d) => (
                  <Link key={d.id} to={`/console/knowledge/drafts/${d.id}`} className="panel tight">
                    <Badge icon={FilePlus2}>{d.draft.title}</Badge>
                    <span className="muted small">
                      From {token(d.ticket_id)}, {ago(d.created_at)}
                    </span>
                  </Link>
                ))}
              </section>
              <All articles={page.articles} limit={page.failure_limit} />
            </>
          );
        }}
      </Loaded>
    </main>
  );
}

/** The estimated failure rate: a dot for the best guess, a line for the 95% interval, dashes for the limit. */
export function Interval({ article: a, limit }: { article: Article; limit: number }) {
  const results = a.helped + a.failed;
  const text =
    results === 0
      ? "No results yet"
      : `Fails ${percent(a.mean)} of the time, 95% interval ${percent(a.low)} to ${percent(a.high)}`;
  const x = (v: number) => `${v * 100}%`;
  return (
    <span className="interval" role="img" aria-label={text}>
      <svg width="100%" height="24" aria-hidden>
        <line x1="0" x2="100%" y1="12" y2="12" stroke="var(--grid)" />
        <line
          x1={x(limit)}
          x2={x(limit)}
          y1="2"
          y2="22"
          stroke="var(--muted)"
          strokeWidth="1.5"
          strokeDasharray="4 3"
        />
        {results > 0 && (
          <>
            <line
              x1={x(a.low)}
              x2={x(a.high)}
              y1="12"
              y2="12"
              stroke="var(--series)"
              strokeWidth="2"
              strokeLinecap="round"
            />
            <circle
              cx={x(a.mean)}
              cy="12"
              r="5"
              fill="var(--series)"
              stroke="var(--surface)"
              strokeWidth="2"
            />
          </>
        )}
      </svg>
      <span className="tip" aria-hidden>
        {text}
      </span>
    </span>
  );
}

function Flagged({ article: a, limit }: { article: Article; limit: number }) {
  const [comment, setComment] = useState("");
  const send = useSend<Schemas["ArticleReview"]>(`/console/articles/${a.id}/review`);
  const review = (retire: boolean) => send.mutate({ retire, comment });
  return (
    <section className="panel" aria-label={a.title}>
      <div className="row between">
        <h3>
          <Link to={`/kb/${a.id}`}>
            {a.id} {a.title}
          </Link>
        </h3>
        <Badge icon={CircleAlert} tone="bad">
          Failing
        </Badge>
      </div>
      <div className="approval">
        <dl className="facts">
          <dt>Results</dt>
          <dd>
            {a.failed} failed, {a.helped} helped
          </dd>
          <dt>Failure rate</dt>
          <dd>
            about {percent(a.mean)}, between {percent(a.low)} and {percent(a.high)}
            <Interval article={a} limit={limit} />
          </dd>
          <dt>Last checked</dt>
          <dd>{formatDay(a.last_reviewed)}</dd>
          <dt>Flagged</dt>
          <dd>{a.flagged_since && ago(a.flagged_since)}</dd>
        </dl>
        <form className="stack" onSubmit={(e: FormEvent) => e.preventDefault()}>
          <div className="field">
            <label htmlFor={`r${a.id}`}>What did you find?</label>
            <textarea id={`r${a.id}`} rows={2} value={comment} onChange={(e) => setComment(e.target.value)} />
          </div>
          <Problem error={send.error} />
          <div className="row">
            <button
              type="button"
              className="button primary"
              disabled={!comment.trim()}
              onClick={() => review(true)}
            >
              Retire article
            </button>
            <button type="button" className="button" disabled={!comment.trim()} onClick={() => review(false)}>
              It's still correct
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}

function All({ articles, limit }: { articles: Article[]; limit: number }) {
  const [search, setSearch] = useState("");
  const words = search.toLowerCase().split(/\s+/);
  const shown = articles.filter((a) => {
    const text = `${a.id} ${a.title} ${category(a.category)}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
  return (
    <section className="stack" aria-labelledby="all">
      <h2 id="all">All articles</h2>
      <div className="field" style={{ maxWidth: "22rem" }}>
        <label htmlFor="search">Search by number, title or topic</label>
        <input id="search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      <div className="panel scroll">
        <table>
          <thead>
            <tr>
              <th>Article</th>
              <th>Topic</th>
              <th>Last checked</th>
              <th className="num">Helped</th>
              <th className="num">Failed</th>
              <th>Failure rate (dashes: limit {percent(limit)})</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((a) => (
              <tr key={a.id}>
                <td>
                  <Link to={`/kb/${a.id}`}>{a.title}</Link>
                  <div className="muted small">
                    <span className="mono">{a.id}</span>
                    {a.audience === "technician" && ", technicians only"}
                    {a.source === "learned" && ", written from a ticket"}
                    {a.retired && ", retired"}
                    {a.flagged && ", failing"}
                  </div>
                </td>
                <td>{category(a.category)}</td>
                <td style={{ whiteSpace: "nowrap" }}>{formatDay(a.last_reviewed)}</td>
                <td className="num">{a.helped}</td>
                <td className="num">{a.failed}</td>
                <td>
                  <Interval article={a} limit={limit} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
