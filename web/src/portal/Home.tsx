import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";
import { type Schemas, useApi, useMe, useSend } from "../api/client";
import { ago, token } from "../components/format";
import { Loaded, Problem, useTitle } from "../components/Page";
import { StatusBadge } from "../components/Status";
import { Attach, type File_ } from "./Attach";
import { OnlineDemo } from "./OnlineDemo";
import { SharedKey } from "./SharedKey";

export function Home() {
  useTitle("My tickets");
  const me = useMe();
  const tickets = useApi<Schemas["TicketRow"][]>("/tickets", 4000);
  return (
    <main id="main" className="page">
      <h1>Hello {me.data?.name.split(" ")[0]}, what isn't working?</h1>
      <div className="home">
        <NewTicket />
        <section aria-labelledby="mine">
          <h2 id="mine">Your tickets</h2>
          <Loaded query={tickets}>
            {(list) =>
              list.length === 0 ? (
                <p className="muted">You have no tickets yet. The ones you send appear here.</p>
              ) : (
                <ul className="ticket-list">
                  {list.map((t) => (
                    <li key={t.id}>
                      <Link to={`/tickets/${t.id}`}>
                        <strong>{t.subject}</strong>
                        <span className="row between">
                          <StatusBadge status={t.status} />
                          <span className="muted small">
                            {token(t.id)}, {ago(t.updated_at)}
                          </span>
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )
            }
          </Loaded>
        </section>
      </div>
    </main>
  );
}

function NewTicket() {
  const navigate = useNavigate();
  const send = useSend<Schemas["NewTicket"], { id: number }>("/tickets");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<File_[]>([]);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    send.mutate({ subject, body, attachments: files }, { onSuccess: ({ id }) => navigate(`/tickets/${id}`) });
  };
  return (
    <form className="panel" onSubmit={submit}>
      <OnlineDemo />
      <SharedKey />
      <div className="field">
        <label htmlFor="subject">In a few words</label>
        <input
          id="subject"
          required
          maxLength={200}
          value={subject}
          onChange={(e) => setSubject(e.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="body">What happens, and since when?</label>
        <textarea
          id="body"
          required
          rows={6}
          maxLength={20000}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          aria-describedby="body-hint"
        />
        <span id="body-hint" className="hint">
          Copy the exact error message if you see one. Never write a password here.
        </span>
      </div>
      <Attach id="files" onChange={setFiles} />
      <Problem error={send.error} />
      <div className="row">
        <button type="submit" className="button primary" disabled={send.isPending}>
          Send ticket
        </button>
        <span className="muted small">
          An automated assistant answers first. A person takes over when it can't help.
        </span>
      </div>
    </form>
  );
}
