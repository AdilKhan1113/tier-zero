import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { type Schemas, useApi, useSend } from "../api/client";
import { ARTICLE_TOPICS, percent, token } from "../components/format";
import { Loaded, Notice, Problem, useTitle } from "../components/Page";
import { ArticleText, PlainText } from "../components/Text";

type Page = Schemas["DraftPage"];
type Content = Schemas["DraftContent"];

export function DraftReview() {
  useTitle("Review article");
  const { id = "" } = useParams();
  const query = useApi<Page>(`/console/drafts/${id}`);
  return (
    <main id="main" className="page">
      <Loaded query={query}>{(page) => <Review key={page.draft.id} page={page} />}</Loaded>
    </main>
  );
}

function Review({ page }: { page: Page }) {
  const { draft: d } = page;
  const navigate = useNavigate();
  const [content, setContent] = useState<Content>(d.final ?? d.draft);
  const [comment, setComment] = useState("");
  const approve = useSend<Schemas["DraftApproval"], { article_id: string }>(
    `/console/drafts/${d.id}/approve`,
  );
  const discard = useSend<{ comment: string }>(`/console/drafts/${d.id}/discard`);
  const change = (part: Partial<Content>) => setContent({ ...content, ...part });
  const unfinished = content.body.includes("TODO");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    approve.mutate({ content, comment }, { onSuccess: ({ article_id }) => navigate(`/kb/${article_id}`) });
  };
  const done = d.status !== "pending";
  const warnings = d.warnings.filter((w) => !w.includes("TODO")); // the form says it next to the button
  return (
    <>
      <div className="stack tight">
        <Link to="/console/knowledge" className="small">
          Knowledge
        </Link>
        <h1>Review a new article</h1>
        <p className="muted">
          Written by {d.model} from ticket{" "}
          <Link className="mono" to={`/console/tickets/${d.ticket_id}`}>
            {token(d.ticket_id)}
          </Link>
        </p>
      </div>
      {warnings.length > 0 && (
        <Notice kind="warn">
          {warnings.map((w) => (
            <p key={w}>{w}</p>
          ))}
        </Notice>
      )}
      {done && (
        <Notice>
          <p>
            {d.status === "approved" ? `Approved as ${d.article_id}` : "Discarded"} by {d.decided_by}
          </p>
        </Notice>
      )}
      <div className="review">
        <div className="stack">
          <section className="panel" aria-labelledby="problem">
            <h2 id="problem">What the employee wrote</h2>
            <strong>{page.subject}</strong>
            <PlainText text={page.body} />
          </section>
          <section className="panel" aria-labelledby="solution">
            <h2 id="solution">What solved it</h2>
            <PlainText text={page.resolution} />
          </section>
          {d.closest_id && (
            <section className="panel tight" aria-labelledby="closest">
              <h2 id="closest">Closest existing article</h2>
              <Link to={`/kb/${d.closest_id}`}>
                {d.closest_id} {page.closest_title}
              </Link>
              <p className="muted small">
                {percent(d.closest_similarity ?? 0)} similar. If it covers the same thing, change that one
                instead.
              </p>
            </section>
          )}
        </div>
        <form className="panel" onSubmit={submit}>
          <h2>New article</h2>
          <div className="field">
            <label htmlFor="title">Title</label>
            <input
              id="title"
              required
              maxLength={120}
              value={content.title}
              onChange={(e) => change({ title: e.target.value })}
            />
          </div>
          <div className="filters">
            <div className="field">
              <label htmlFor="category">Topic</label>
              <select
                id="category"
                value={content.category}
                onChange={(e) => change({ category: e.target.value as Content["category"] })}
              >
                {Object.entries(ARTICLE_TOPICS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="audience">Who may read it</label>
              <select
                id="audience"
                value={content.audience}
                onChange={(e) => change({ audience: e.target.value as Content["audience"] })}
              >
                <option value="employee">Everyone</option>
                <option value="technician">Technicians only</option>
              </select>
            </div>
          </div>
          <div className="field">
            <label htmlFor="text">Text</label>
            <textarea
              id="text"
              className="body"
              required
              value={content.body}
              onChange={(e) => change({ body: e.target.value })}
              aria-describedby="text-hint"
            />
            <span id="text-hint" className="hint">
              Start each part with ## and a heading. Number the steps.
            </span>
          </div>
          <details>
            <summary>Preview</summary>
            <ArticleText text={content.body} />
          </details>
          <div className="field">
            <label htmlFor="comment">Comment (needed to discard)</label>
            <input id="comment" value={comment} onChange={(e) => setComment(e.target.value)} />
          </div>
          {unfinished && !done && (
            <Notice kind="warn">
              <p>Replace every TODO first. The ticket didn't say what belongs there.</p>
            </Notice>
          )}
          <Problem error={approve.error ?? discard.error} />
          {!done && (
            <div className="row">
              <button type="submit" className="button primary" disabled={unfinished || approve.isPending}>
                Approve and publish
              </button>
              <button
                type="button"
                className="button"
                disabled={!comment.trim() || discard.isPending}
                onClick={() =>
                  discard.mutate({ comment }, { onSuccess: () => navigate("/console/knowledge") })
                }
              >
                Discard
              </button>
            </div>
          )}
        </form>
      </div>
    </>
  );
}
