import { type FormEvent, useState } from "react";
import { Link, useParams } from "react-router";
import { type Schemas, useApi, useMe, useSend } from "../api/client";
import { category, formatTime, token } from "../components/format";
import { Loaded, Notice, Problem, useTitle } from "../components/Page";
import { RiskBadge, SlaClock, StatusBadge } from "../components/Status";
import { withCitations } from "../components/Text";
import { Thread } from "../portal/Thread";
import { Trace } from "./Trace";

type Ticket = Schemas["ConsoleTicket"];
type Handover = {
  reason?: string;
  symptoms?: string;
  checked?: string[];
  ruled_out?: string[];
  next_step?: string;
};

const DECISION: Record<string, string> = {
  resolve: "Answered by the agent",
  clarify: "Asked the employee a question",
  escalate: "Passed to a technician",
  refuse: "Refused",
};

export function TicketView() {
  const { id = "" } = useParams();
  const query = useApi<Ticket>(`/console/tickets/${id}`, 2000);
  useTitle(query.data?.ticket.subject ?? token(Number(id)));
  return (
    <main id="main" className="page">
      <Loaded query={query}>
        {(page) => (
          <>
            <Header page={page} />
            <div className="ticket">
              <div className="stack">
                <Safety page={page} />
                <Summary page={page} />
                <Thread
                  first={{
                    name: page.requester?.name ?? page.ticket.contact_email,
                    body: page.ticket.body,
                    at: page.ticket.created_at,
                  }}
                  messages={page.messages}
                  own="technician"
                />
                {page.attachments.map((a) => (
                  <details key={a.name}>
                    <summary>Attachment: {a.name}</summary>
                    <pre className="panel scroll small mono">{a.content}</pre>
                  </details>
                ))}
                <Work key={page.messages.length} ticket={page.ticket} />
              </div>
              <Side page={page} />
            </div>
          </>
        )}
      </Loaded>
    </main>
  );
}

function Header({ page: { ticket: t, clocks } }: { page: Ticket }) {
  return (
    <div className="stack tight">
      <Link to="/console" className="small">
        All tickets
      </Link>
      <h1>{t.subject}</h1>
      <div className="row">
        <span className="mono">{token(t.id)}</span>
        <strong>{t.priority ?? "No priority yet"}</strong>
        <span>
          {[category(t.category), t.system === "unknown" ? "" : t.system].filter(Boolean).join(", ")}
        </span>
        <StatusBadge status={t.status} staff />
        <RiskBadge risk={t.risk} />
        {clocks.map((c) => (
          <SlaClock key={c.target} clock={c} />
        ))}
      </div>
    </div>
  );
}

function Safety({ page: { ticket: t } }: { page: Ticket }) {
  if (t.risk === "low") return null;
  return (
    <Notice kind={t.risk === "high" ? "bad" : "warn"}>
      <strong>
        {t.risk === "high"
          ? "This looks like an attempt to manipulate the help desk"
          : "Look twice at this ticket"}
      </strong>
      <ul>
        {t.risk_reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      {t.risk === "high" && (
        <p>The agent proposed nothing. Contact the person in another way before you act.</p>
      )}
    </Notice>
  );
}

function Summary({ page: { ticket: t, runs, action } }: { page: Ticket }) {
  const handover = runs.at(-1)?.result.handover as Handover | undefined;
  return (
    <>
      {action?.status === "waiting_approval" && (
        <Notice kind="warn">
          <p>
            This ticket waits for a decision about an account change.{" "}
            <Link to="/console/approvals">Go to approvals</Link>
          </p>
        </Notice>
      )}
      {t.decision && (
        <section className="panel" aria-labelledby="summary">
          <h2 id="summary">
            {t.decision === "resolve" && t.status === "with_technician"
              ? "The agent's answer didn't help"
              : DECISION[t.decision]}
          </h2>
          <p>{t.decision_reason}</p>
          {handover && t.decision !== "resolve" && (
            <dl className="facts">
              {handover.symptoms && (
                <>
                  <dt>Problem</dt>
                  <dd>{handover.symptoms}</dd>
                </>
              )}
              {handover.checked?.length ? (
                <>
                  <dt>Checked</dt>
                  <dd>
                    {handover.checked.map((c) => (
                      <div key={c}>{c}</div>
                    ))}
                  </dd>
                </>
              ) : null}
              {handover.ruled_out?.length ? (
                <>
                  <dt>Ruled out</dt>
                  <dd>{handover.ruled_out.join(", ")}</dd>
                </>
              ) : null}
              {handover.next_step && (
                <>
                  <dt>Next step</dt>
                  <dd>{withCitations(handover.next_step)}</dd>
                </>
              )}
            </dl>
          )}
        </section>
      )}
    </>
  );
}

const TABS = [
  ["reply", "Reply to the employee", "Send reply"],
  ["note", "Internal note", "Save note"],
  ["resolve", "Resolve", "Resolve ticket"],
] as const;

function Work({ ticket }: { ticket: Schemas["Ticket"] }) {
  const me = useMe();
  const [tab, setTab] = useState<(typeof TABS)[number][0]>("reply");
  const [body, setBody] = useState("");
  const [article, setArticle] = useState("");
  const send = useSend<object>(`/console/tickets/${ticket.id}/${tab}`);
  const assign = useSend(`/console/tickets/${ticket.id}/assign`);
  const [, label, button] = TABS.find(([t]) => t === tab) ?? TABS[0];
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const payload = tab === "resolve" ? { resolution: body, article_id: article || null } : { body };
    send.mutate(payload, { onSuccess: () => setBody("") });
  };
  if (ticket.status === "closed") return null;
  return (
    <section className="panel" aria-label="Work on this ticket">
      <div className="row between">
        <fieldset className="row" style={{ border: 0, padding: 0, margin: 0 }}>
          <legend className="sr">What do you want to do?</legend>
          {TABS.map(([value, text]) => (
            <label key={value} className="row" style={{ gap: "0.35rem" }}>
              <input type="radio" name="work" checked={tab === value} onChange={() => setTab(value)} />
              {text}
            </label>
          ))}
        </fieldset>
        {ticket.assigned_to !== me.data?.employee_id && (
          <button type="button" className="button" onClick={() => assign.mutate()}>
            Assign to me
          </button>
        )}
      </div>
      <form className="stack" onSubmit={submit}>
        <div className="field">
          <label htmlFor="work">{tab === "resolve" ? "What solved it?" : label}</label>
          <textarea
            id="work"
            required
            value={body}
            onChange={(e) => setBody(e.target.value)}
            aria-describedby="work-hint"
          />
          <span id="work-hint" className="hint">
            {tab === "resolve"
              ? "Write the steps. If you don't name an article, the agent drafts a new one from this text."
              : tab === "note"
                ? "Only the IT team sees this."
                : "The employee sees this in the portal, and by email if they wrote by email."}
          </span>
        </div>
        {tab === "resolve" && (
          <div className="field" style={{ maxWidth: "14rem" }}>
            <label htmlFor="article">Article that helped (optional)</label>
            <input
              id="article"
              value={article}
              onChange={(e) => setArticle(e.target.value)}
              placeholder="KB-032"
            />
          </div>
        )}
        <Problem error={send.error ?? assign.error} />
        <div>
          <button type="submit" className="button primary" disabled={send.isPending}>
            {button}
          </button>
        </div>
      </form>
    </section>
  );
}

const EVENTS: Record<string, string> = {
  action_proposed: "Change proposed",
  code_sent: "Code sent to the registered phone",
  wrong_code: "Wrong code",
  identity_confirmed: "Identity confirmed with a code",
  action_approved: "Change approved",
  action_rejected: "Change rejected",
  directory_changed: "Change made",
  action_cancelled: "Change cancelled",
  ticket_resolve: "Answered by the agent",
  ticket_clarify: "Agent asked a question",
  ticket_escalate: "Passed to a technician",
  ticket_refuse: "Refused",
  ticket_resolved: "Resolved by a technician",
  ticket_assigned: "Assigned",
  ticket_reopened: "Opened again: it didn't help",
  resolution_confirmed: "Employee confirmed that it works",
};
const plain = (event: string) =>
  EVENTS[event] ?? event.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

function Side({ page: { requester, runs, audit, ticket } }: { page: Ticket }) {
  return (
    <div className="stack">
      <section className="panel" aria-labelledby="person">
        <h2 id="person">{requester?.name ?? "Unknown sender"}</h2>
        <dl className="facts">
          {requester && (
            <>
              <dt>Role</dt>
              <dd>{requester.title}</dd>
              <dt>Office</dt>
              <dd>{requester.location}</dd>
              <dt>Staff number</dt>
              <dd className="mono">{requester.employee_id}</dd>
            </>
          )}
          <dt>Came in by</dt>
          <dd>{ticket.channel === "email" ? `Email from ${ticket.contact_email}` : "Portal"}</dd>
        </dl>
      </section>
      {runs
        .slice()
        .reverse()
        .map((run, i) => (
          <section key={run.id} className="panel" aria-label="What the agent did">
            <h2>{i === 0 ? "What the agent did" : `Earlier run, ${formatTime(run.started_at)}`}</h2>
            <Trace run={run} />
          </section>
        ))}
      {audit.length > 0 && (
        <section className="panel" aria-labelledby="audit">
          <h2 id="audit">Audit log</h2>
          <ul className="ticket-list small">
            {audit.map((a) => (
              <li key={`${a.at}-${a.event}`} style={{ padding: "0.4rem 0" }}>
                <strong>{plain(a.event)}</strong>
                <div className="muted">
                  {a.actor}, {formatTime(a.at)}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
