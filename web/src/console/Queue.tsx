import { Link, useSearchParams } from "react-router";
import { type Schemas, useApi } from "../api/client";
import { ago, category, token } from "../components/format";
import { Loaded, useTitle } from "../components/Page";
import { RiskBadge, SlaClock, StatusBadge } from "../components/Status";

const QUEUES = ["Accounts", "Network", "Devices", "M365", "Security", "Service Desk"];
const STATUSES = [
  ["open", "All open tickets"],
  ["with_technician", "Needs a technician"],
  ["waiting_approval", "Needs approval"],
  ["waiting_employee", "Waiting for employee"],
  ["resolved", "Resolved"],
  ["closed", "Closed"],
  ["all", "Every ticket"],
];

export function Queue() {
  useTitle("Tickets");
  const [params, setParams] = useSearchParams();
  const page = useApi<Schemas["QueuePage"]>(`/console/tickets?${params}`, 3000);
  const choose = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next, { replace: true });
  };
  return (
    <main id="main" className="page">
      <h1>Tickets</h1>
      <div className="filters">
        <div className="field">
          <label htmlFor="status">Show</label>
          <select
            id="status"
            value={params.get("status") ?? "open"}
            onChange={(e) => choose("status", e.target.value)}
          >
            {STATUSES.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="team">Team</label>
          <select
            id="team"
            value={params.get("queue") ?? ""}
            onChange={(e) => choose("queue", e.target.value)}
          >
            <option value="">All teams</option>
            {QUEUES.map((q) => (
              <option key={q} value={q}>
                {q}
                {page.data?.counts[q] ? ` (${page.data.counts[q]} open)` : ""}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="priority">Priority</label>
          <select
            id="priority"
            value={params.get("priority") ?? ""}
            onChange={(e) => choose("priority", e.target.value)}
          >
            <option value="">All priorities</option>
            {["P1", "P2", "P3", "P4"].map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        </div>
      </div>
      <Loaded query={page}>
        {({ tickets }) =>
          tickets.length === 0 ? (
            <p className="muted">No tickets match. New ones appear here by themselves.</p>
          ) : (
            <div className="panel scroll">
              <table className="queue">
                <thead>
                  <tr>
                    <th>Priority</th>
                    <th>Ticket</th>
                    <th>Team</th>
                    <th>Status</th>
                    <th>Deadlines</th>
                  </tr>
                </thead>
                <tbody>
                  {tickets.map((t) => (
                    <tr key={t.id}>
                      <td>
                        <strong>{t.priority ?? "New"}</strong>
                      </td>
                      <td>
                        <Link to={`/console/tickets/${t.id}`}>{t.subject}</Link>
                        <div className="muted small">
                          <span className="mono">{token(t.id)}</span>, {t.requester}, {ago(t.created_at)}
                        </div>
                        <RiskBadge risk={t.risk} />
                      </td>
                      <td>
                        {t.queue ?? category(t.category)}
                        <div className="muted small">{t.assigned_to}</div>
                      </td>
                      <td>
                        <StatusBadge status={t.status} staff />
                      </td>
                      <td>
                        {t.clocks.map((c) => (
                          <SlaClock key={c.target} clock={c} />
                        ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Loaded>
    </main>
  );
}
