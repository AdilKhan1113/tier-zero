import { ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { type Schemas, useApi, useSend } from "../api/client";
import { formatTime, token } from "../components/format";
import { Loaded, Notice, Problem, useTitle } from "../components/Page";
import { Badge } from "../components/Status";

type Approval = Schemas["Approval"];
const WHAT: Record<string, string> = {
  unlock: "Unlock the account of",
  password_reset: "Reset the password of",
};
const RESULT: Record<string, string> = {
  approved: "Approved, being made",
  executed: "Approved and made",
  rejected: "Rejected",
  cancelled: "Cancelled",
};

export function Approvals() {
  useTitle("Approvals");
  const query = useApi<{ waiting: Approval[]; decided: Approval[] }>("/console/approvals", 2000);
  return (
    <main id="main" className="page">
      <div className="stack tight">
        <h1>Approvals</h1>
        <p className="muted prose">
          The agent can only ask for these changes. Nothing happens to an account until a technician approves
          it here.
        </p>
      </div>
      <Loaded query={query}>
        {({ waiting, decided }) => (
          <>
            {waiting.length === 0 && <p>Nothing is waiting for a decision.</p>}
            {waiting.map((a) => (
              <Request key={a.action.id} item={a} />
            ))}
            <Limits />
            {decided.length > 0 && <Decided items={decided} />}
          </>
        )}
      </Loaded>
    </main>
  );
}

function Request({ item: { action: a, ...item } }: { item: Approval }) {
  const [comment, setComment] = useState("");
  const send = useSend<Schemas["Decision"]>(`/console/approvals/${a.id}`);
  const decide = (approve: boolean) => send.mutate({ approve, comment });
  const title = `${WHAT[a.kind] ?? a.kind} ${item.target.name}`;
  return (
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
      <div className="approval">
        <div className="stack">
          {(a.risk_flags.length > 0 || item.risk !== "low") && (
            <Notice kind="warn">
              {[...a.risk_flags, ...item.risk_reasons].map((f) => (
                <p key={f}>{f}</p>
              ))}
            </Notice>
          )}
          <dl className="facts">
            <dt>Asked by</dt>
            <dd>
              {item.requester.name}, {item.requester.title}, {item.requester.location}
            </dd>
            <dt>Ticket</dt>
            <dd>
              <Link to={`/console/tickets/${a.ticket_id}`}>
                {token(a.ticket_id)} {item.subject}
              </Link>
            </dd>
            <dt>Why</dt>
            <dd>{a.reason}</dd>
            <dt>Account now</dt>
            <dd>
              {item.account_status}, {item.failed_logins} failed sign-ins
            </dd>
            <dt>Identity</dt>
            <dd>
              {a.verified_at
                ? `Code from the registered phone, ${formatTime(a.verified_at)}`
                : "Not confirmed"}
            </dd>
          </dl>
        </div>
        <form className="stack" onSubmit={(e) => e.preventDefault()}>
          <div className="field">
            <label htmlFor={`c${a.id}`}>Reason for your decision</label>
            <textarea
              id={`c${a.id}`}
              rows={3}
              maxLength={1000}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              aria-describedby={`h${a.id}`}
            />
            <span id={`h${a.id}`} className="hint">
              It goes into the audit log with your name.
            </span>
          </div>
          <Problem error={send.error} />
          <div className="row">
            <button
              type="button"
              className="button primary"
              disabled={!comment.trim() || send.isPending}
              onClick={() => decide(true)}
            >
              Approve
            </button>
            <button
              type="button"
              className="button"
              disabled={!comment.trim() || send.isPending}
              onClick={() => decide(false)}
            >
              Reject
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}

function Limits() {
  return (
    <details>
      <summary>What the safety checks can't do</summary>
      <div className="prose panel" style={{ marginTop: "0.75rem" }}>
        <ul>
          <li>They recognise known tricks. A new one can look like an ordinary ticket.</li>
          <li>A code shows who holds the phone. It doesn't show who is asking them to type it.</li>
          <li>The agent can misread a ticket. Read the employee's own words before you approve.</li>
        </ul>
      </div>
    </details>
  );
}

function Decided({ items }: { items: Approval[] }) {
  return (
    <section className="panel" aria-labelledby="decided">
      <h2 id="decided">Decided</h2>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Change</th>
              <th>Decision</th>
              <th>Reason</th>
              <th>Ticket</th>
            </tr>
          </thead>
          <tbody>
            {items.map(({ action: a, target }) => (
              <tr key={a.id}>
                <td>
                  {WHAT[a.kind] ?? a.kind} {target.name}
                  {a.risk_flags.length > 0 && (
                    <div>
                      <Badge icon={ShieldAlert} tone="warn">
                        {a.risk_flags.join(", ")}
                      </Badge>
                    </div>
                  )}
                </td>
                <td>
                  {RESULT[a.status] ?? a.status}
                  <div className="muted small">
                    {a.decided_by}, {a.decided_at && formatTime(a.decided_at)}
                  </div>
                </td>
                <td>{a.comment}</td>
                <td>
                  <Link className="mono" to={`/console/tickets/${a.ticket_id}`}>
                    {token(a.ticket_id)}
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
