import { type Schemas, useApi, useSend } from "../api/client";
import { ago } from "../components/format";
import { Loaded, Problem, useTitle } from "../components/Page";

const NAMES: Record<string, string> = {
  agent: "Agent",
  daily_digest: "Daily summary",
  email_intake: "Email intake",
  email_replies: "Email replies",
  followups: "Reminders",
  learning: "Article drafts",
  sla_timers: "Deadline warnings",
  staleness: "Failing articles",
};

export function Automations() {
  useTitle("Automations");
  const query = useApi<Schemas["Automation"][]>("/console/automations", 3000);
  const send = useSend<{ name: string; enabled: boolean }>(({ name }) => `/console/automations/${name}`);
  return (
    <main id="main" className="page">
      <div className="stack tight">
        <h1>Automations</h1>
        <p className="muted prose">
          Turn off anything that misbehaves. Work that arrives meanwhile is kept and done when you turn it on
          again.
        </p>
      </div>
      <Problem error={send.error} />
      <Loaded query={query}>
        {(list) => (
          <ul className="panel switches" style={{ gap: 0 }}>
            {list.map((a) => (
              <li key={a.name}>
                <div>
                  <strong id={a.name}>{NAMES[a.name] ?? a.name}</strong>
                  <div>{a.description}</div>
                  <div className="muted small">
                    {a.last_run_at ? `Last ran ${ago(a.last_run_at)}` : "Hasn't run yet"}
                    {a.last_result && `: ${a.last_result}`}
                  </div>
                </div>
                <div className="row">
                  <span className="small" aria-hidden>
                    {a.enabled ? "On" : "Off"}
                  </span>
                  <button
                    type="button"
                    role="switch"
                    className="switch"
                    aria-checked={a.enabled}
                    aria-labelledby={a.name}
                    onClick={() => send.mutate({ name: a.name, enabled: !a.enabled })}
                  />
                </div>
              </li>
            ))}
          </ul>
        )}
      </Loaded>
    </main>
  );
}
