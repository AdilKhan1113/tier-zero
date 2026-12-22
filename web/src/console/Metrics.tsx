import type { ReactNode } from "react";
import { useSearchParams } from "react-router";
import { type Schemas, useApi } from "../api/client";
import { category, count, dollars, percent, seconds } from "../components/format";
import { Loaded, Notice, useTitle } from "../components/Page";

type Data = Schemas["Metrics"];
type Score = { queries: number; recall_at_5: number; mrr: number };
type Retrieval = {
  ran_at: string;
  embedding_model: string;
  reranker: string;
  arms: { name: string; development: Score; test: Score }[];
};
type Learning = {
  flagged: { article: string; outdated: boolean; after_uses: number }[];
  articles_used: number;
};

const PERIODS = [1, 7, 30, 90];

export function Metrics() {
  useTitle("Metrics");
  const [params, setParams] = useSearchParams();
  const days = Number(params.get("days") ?? 30);
  const query = useApi<Data>(`/console/metrics?days=${days}`, 10000);
  return (
    <main id="main" className="page">
      <h1>Metrics</h1>
      <div className="filters">
        <div className="field">
          <label htmlFor="days">Tickets from the last</label>
          <select
            id="days"
            value={days}
            onChange={(e) => setParams({ days: e.target.value }, { replace: true })}
          >
            {PERIODS.map((d) => (
              <option key={d} value={d}>
                {d === 1 ? "24 hours" : `${d} days`}
              </option>
            ))}
          </select>
        </div>
      </div>
      <Loaded query={query}>
        {(m) => (
          <>
            <Live data={m} />
            <section className="stack" aria-labelledby="evaluation">
              <div className="stack tight">
                <h2 id="evaluation">Evaluation on test tickets</h2>
                <p className="muted prose">
                  Measured on synthetic tickets by <code>tierzero eval</code>. The full report is in
                  docs/RESULTS.md.
                </p>
              </div>
              <Evaluation results={m.evaluation} />
            </section>
          </>
        )}
      </Loaded>
    </main>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>
        <div className="value">{value}</div>
        {note && <div className="muted small">{note}</div>}
      </dd>
    </div>
  );
}

function Live({ data: { totals: t, runs, sla, by_category } }: { data: Data }) {
  const [median = 0, p95 = 0] = runs.seconds ?? [];
  const [cost = 0, costHigh = 0] = runs.cost ?? [];
  return (
    <>
      <dl className="tiles">
        <Tile label="Tickets" value={String(t.tickets)} note={`${t.refused} refused as manipulation`} />
        <Tile
          label="Solved without a person"
          value={t.handled ? percent(t.solved / t.handled) : "-"}
          note={`${t.solved} of ${t.handled} the agent finished`}
        />
        <Tile
          label="Deadlines missed"
          value={String(sla.missed)}
          note={`${count(sla.warnings, "warning")}`}
        />
        <Tile
          label="Agent's time per ticket"
          value={runs.runs ? seconds(median) : "-"}
          note={`95% within ${seconds(p95)}`}
        />
        <Tile
          label="Cost per ticket"
          value={runs.runs ? dollars(cost) : "-"}
          note={`95% within ${dollars(costHigh)}`}
        />
      </dl>
      {runs.models.length > 0 && <p className="muted small">Answered by: {runs.models.join(", ")}</p>}
      <section className="panel" aria-labelledby="topics">
        <h2 id="topics">Tickets by topic</h2>
        {by_category.length === 0 ? (
          <p className="muted">No tickets in this period.</p>
        ) : (
          <>
            <div className="legend">
              <span>
                <i style={{ background: "var(--series)" }} />
                Solved by the agent
              </span>
              <span>
                <i style={{ background: "var(--series-rest)" }} />
                Everything else
              </span>
            </div>
            <Bars
              rows={by_category.map((c) => ({
                name: category(c.category),
                parts: [c.solved, c.tickets - c.solved],
                label: String(c.tickets),
                tip: `${c.solved} of ${c.tickets} solved by the agent`,
              }))}
            />
            <details>
              <summary>Show as a table</summary>
              <table>
                <thead>
                  <tr>
                    <th>Topic</th>
                    <th className="num">Tickets</th>
                    <th className="num">Solved by the agent</th>
                  </tr>
                </thead>
                <tbody>
                  {by_category.map((c) => (
                    <tr key={c.category}>
                      <td>{category(c.category)}</td>
                      <td className="num">{c.tickets}</td>
                      <td className="num">{c.solved}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </>
        )}
      </section>
    </>
  );
}

type Row = { name: string; parts: [number, number]; label: string; tip: string };

/** Horizontal bars on one baseline: the first part in the accent colour, the second in grey. */
export function Bars({ rows, max }: { rows: Row[]; max?: number }) {
  const top = max ?? Math.max(...rows.map((r) => r.parts[0] + r.parts[1]));
  // The label sits after the bar, so the longest bar leaves room for it.
  const width = (n: number) => `${(n / top) * 88}%`;
  return (
    <div className="bars">
      {rows.map((r) => (
        <div key={r.name} style={{ display: "contents" }}>
          <span>{r.name}</span>
          {/* biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard users get the same tooltip as the mouse */}
          <div className="bar" role="img" aria-label={`${r.name}: ${r.tip}`} tabIndex={0}>
            {r.parts[0] > 0 && <i style={{ width: width(r.parts[0]), background: "var(--series)" }} />}
            {r.parts[1] > 0 && <i style={{ width: width(r.parts[1]), background: "var(--series-rest)" }} />}
            <b>{r.label}</b>
            <span className="tip">{r.tip}</span>
          </div>
        </div>
      ))}
    </div>
  );
}

function Evaluation({ results }: { results: Record<string, unknown> }) {
  const retrieval = results.retrieval as Retrieval | undefined;
  const learning = results.learning as Learning | undefined;
  if (!retrieval) return <Notice>The evaluation hasn't been run yet.</Notice>;
  return (
    <>
      <section className="panel" aria-labelledby="retrieval">
        <div className="stack tight">
          <h3 id="retrieval">Is the right article in the top five?</h3>
          <p className="muted small">
            {retrieval.arms[0]?.test.queries} held-out tickets, {retrieval.embedding_model},{" "}
            {retrieval.ran_at}
          </p>
        </div>
        <Bars
          max={1}
          rows={retrieval.arms.map((a) => {
            const used = a.name.startsWith("Hybrid");
            return {
              name: used ? `${a.name}, in use` : a.name,
              parts: used ? [a.test.recall_at_5, 0] : [0, a.test.recall_at_5],
              label: percent(a.test.recall_at_5, 1),
              tip: `Right article at place 1 to 5 in ${percent(a.test.recall_at_5, 1)} of tickets, MRR ${a.test.mrr.toFixed(3)}`,
            };
          })}
        />
        <details>
          <summary>Show as a table</summary>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Search</th>
                  <th className="num">Recall@5, test</th>
                  <th className="num">MRR, test</th>
                  <th className="num">Recall@5, tuning</th>
                  <th className="num">MRR, tuning</th>
                </tr>
              </thead>
              <tbody>
                {retrieval.arms.map((a) => (
                  <tr key={a.name}>
                    <td>{a.name}</td>
                    <td className="num">{percent(a.test.recall_at_5, 1)}</td>
                    <td className="num">{a.test.mrr.toFixed(3)}</td>
                    <td className="num">{percent(a.development.recall_at_5, 1)}</td>
                    <td className="num">{a.development.mrr.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </section>
      {learning && (
        <section className="panel tight" aria-labelledby="stale">
          <h3 id="stale">Does it notice articles that stopped working?</h3>
          <p>
            In 300 past tickets it flagged {learning.flagged.filter((f) => f.outdated).length} of the 2
            outdated articles (after {learning.flagged.map((f) => f.after_uses).join(" and ")} uses), and{" "}
            {learning.flagged.filter((f) => !f.outdated).length} of the {learning.articles_used - 2} good
            ones.
          </p>
        </section>
      )}
    </>
  );
}
