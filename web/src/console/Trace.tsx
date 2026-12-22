import type { ReactNode } from "react";
import { Link } from "react-router";
import type { Schemas } from "../api/client";
import { dollars, seconds } from "../components/format";

type Usage = Partial<
  Record<"input_tokens" | "cached_tokens" | "output_tokens" | "cost_usd" | "model_calls", number>
>;
type Source = {
  ref: string;
  title: string;
  similarity?: number;
  vector_rank?: number | null;
  keyword_rank?: number | null;
  rerank_score?: number | null;
};
type Call = { tool: string; args: Record<string, unknown>; ok: boolean; summary: string };
type Detail = {
  sources?: Source[];
  conflicts?: string[];
  similar_tickets?: string[];
  calls?: Call[];
  problems?: unknown[];
  reasons?: string[];
};
export type Entry = { node: string; at: string; ms: number; summary: string; detail: Detail; usage: Usage };

const STOPS: Record<string, string> = {
  intake: "Read the ticket",
  screen: "Check for manipulation",
  classify: "Classify",
  retrieve: "Search the knowledge base",
  act: "Decide what to check",
  tools: "Use tools",
  draft: "Write the answer",
  verify: "Check every sentence",
  route: "Decide",
  confirm_identity: "Employee's one-time code",
  await_approval: "Technician's approval",
  execute: "Make the change",
  finalise: "Send the answer",
};
const PEOPLE = ["confirm_identity", "await_approval"];

function tokens(u: Usage): string {
  if (!u.model_calls) return "";
  const cached = u.cached_tokens ? ` (${u.cached_tokens.toLocaleString("en")} cached)` : "";
  const cost = u.cost_usd ? `, ${dollars(u.cost_usd)}` : ""; // a free key and a local model have no known price
  return `${(u.input_tokens ?? 0).toLocaleString("en")} tokens in${cached}, ${(u.output_tokens ?? 0).toLocaleString("en")} out${cost}`;
}

function SourceLink({ reference }: { reference: string }) {
  const [article, section] = reference.split(" §");
  return (
    <Link className="cite" to={`/kb/${article}${section ? `#s${section}` : ""}`}>
      {reference}
    </Link>
  );
}

function Details({ detail }: { detail: Detail }) {
  const {
    sources = [],
    conflicts = [],
    similar_tickets = [],
    calls = [],
    problems = [],
    reasons = [],
  } = detail;
  const parts: ReactNode[] = [];
  if (sources.length)
    parts.push(
      <div key="sources" className="scroll">
        <table>
          <thead>
            <tr>
              <th>Source</th>
              <th className="num">Similarity</th>
              <th className="num">Meaning rank</th>
              <th className="num">Word rank</th>
            </tr>
          </thead>
          <tbody>
            {sources.map((s) => (
              <tr key={s.ref}>
                <td>
                  <SourceLink reference={s.ref} /> {s.title}
                </td>
                <td className="num">{s.similarity?.toFixed(2)}</td>
                <td className="num">{s.vector_rank ?? "-"}</td>
                <td className="num">{s.keyword_rank ?? "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>,
    );
  for (const [key, title, lines] of [
    ["conflicts", "Articles that disagree", conflicts],
    ["reasons", "Reasons", reasons],
    ["problems", "Problems", problems.map((p) => (typeof p === "string" ? p : JSON.stringify(p)))],
    ["similar", "Similar solved tickets", similar_tickets],
  ] as const)
    if (lines.length)
      parts.push(
        <div key={key}>
          <strong>{title}</strong>
          <ul>
            {lines.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        </div>,
      );
  for (const [i, c] of calls.entries())
    parts.push(
      <div key={`${c.tool}-${i}`}>
        <code>
          {c.tool}({Object.values(c.args).map(String).join(", ")})
        </code>
        <div>{c.ok ? c.summary : `Refused: ${c.summary}`}</div>
      </div>,
    );
  if (!parts.length) return null;
  return (
    <details>
      <summary>Details</summary>
      <div className="stack">{parts}</div>
    </details>
  );
}

const has = (d: Detail) => Object.values(d).some((v) => Array.isArray(v) && v.length > 0);

/** What the agent did, step by step. */
export function Trace({ run }: { run: Schemas["Run"] }) {
  const entries = run.trace as unknown as Entry[];
  const total = run.usage as Usage & { seconds?: number };
  return (
    <div className="stack">
      <p className="muted small">
        {run.model}, {seconds(total.seconds ?? 0)} of work
        {total.model_calls ? `, ${tokens(total)}` : ""}
      </p>
      <ol className="route">
        {entries.map((e, i) => (
          <li
            // biome-ignore lint/suspicious/noArrayIndexKey: entries are only ever added at the end
            key={i}
            className={
              e.summary.startsWith("Model failure") ? "stopped" : PEOPLE.includes(e.node) ? "person" : ""
            }
          >
            <div className="row between">
              <strong>{STOPS[e.node] ?? e.node}</strong>
              <span className="muted small">{seconds(e.ms / 1000)}</span>
            </div>
            <div className="small" style={{ overflowWrap: "anywhere" }}>
              {e.summary}
            </div>
            {e.usage?.model_calls ? <div className="muted small">{tokens(e.usage)}</div> : null}
            {has(e.detail) && <Details detail={e.detail} />}
          </li>
        ))}
        {"unavailable" in run.result && (
          <li className="stopped">
            <strong>The rules took over</strong>
            <div className="small">Nothing from this run was sent. The ticket started again.</div>
          </li>
        )}
        {run.status === "waiting" && (
          <li className="person">
            <strong>Waiting for a person</strong>
          </li>
        )}
      </ol>
    </div>
  );
}
