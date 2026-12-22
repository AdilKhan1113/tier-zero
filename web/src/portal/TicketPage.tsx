import { Paperclip } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { useParams } from "react-router";
import { type Schemas, useApi, useMe, useSend } from "../api/client";
import { ago, token } from "../components/format";
import { Loaded, Notice, Problem, useTitle } from "../components/Page";
import { Badge, StatusBadge } from "../components/Status";
import { Attach, type File_ } from "./Attach";
import { Thread } from "./Thread";

const CLOSED: Record<string, string> = {
  confirmed: "You told us that it works. This ticket is closed.",
  "no response": "We closed this ticket because we didn't hear from you.",
};

export function TicketPage() {
  const { id = "" } = useParams();
  const me = useMe();
  const ticket = useApi<Schemas["TicketOut"]>(`/tickets/${id}`, 2000);
  useTitle(ticket.data?.subject ?? token(Number(id)));
  const status = ticket.data?.status;
  return (
    <main id="main" className="page">
      <Loaded query={ticket}>
        {(t) => (
          <>
            <div className="stack tight">
              <h1>{t.subject}</h1>
              <div className="row" role="status">
                <span className="mono">{token(t.id)}</span>
                <StatusBadge status={t.status} />
              </div>
            </div>
            <div className="with-aside">
              <div className="stack">
                <Thread
                  first={{ name: me.data?.name ?? "You", body: t.body, at: t.created_at }}
                  messages={t.messages}
                  own="employee"
                />
                {t.attachments.map((name) => (
                  <Badge key={name} icon={Paperclip}>
                    {name}
                  </Badge>
                ))}
                {(status === "new" || status === "working") && (
                  <Notice>
                    <p>We're looking at this now. The answer appears here by itself.</p>
                  </Notice>
                )}
                {status === "waiting_identity" && <CodeForm id={t.id} />}
                {status === "waiting_approval" && (
                  <Notice>
                    <p>Your code was right. A technician now checks the change before it's made.</p>
                  </Notice>
                )}
                {status === "closed" && (
                  <Notice>
                    <p>{CLOSED[t.close_reason ?? ""] ?? "This ticket is closed."} Reply to open it again.</p>
                  </Notice>
                )}
                <Reply key={t.messages.length} id={t.id} answered={status === "resolved"} />
              </div>
              <Phone name={me.data?.name ?? ""} />
            </div>
          </>
        )}
      </Loaded>
    </main>
  );
}

const CODE_RESULT: Record<string, string> = {
  wrong: "That code isn't right. Check the text message and try again.",
  expired: "That code has expired. Ask for a new one.",
  cancelled: "That was the third wrong code, so we stopped the change. Our security team will contact you.",
};
const NEW_CODE: Record<string, string> = {
  sent: "We sent a new code to your phone.",
  "still valid": "The last code we sent still works.",
  "no more codes": "We can't send more codes for this ticket. Reply below and a person will help you.",
  "not waiting": "This ticket no longer needs a code.",
};

function CodeForm({ id }: { id: number }) {
  const [code, setCode] = useState("");
  const verify = useSend<{ code: string }, { result: string }>(`/tickets/${id}/code`);
  const again = useSend<void, { result: string }>(`/tickets/${id}/new-code`);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    verify.mutate({ code }, { onSuccess: () => setCode("") });
  };
  const wrong = CODE_RESULT[verify.data?.result ?? ""];
  return (
    <form className="panel" onSubmit={submit}>
      <div className="field">
        <label htmlFor="code">Type the code we sent to your phone</label>
        <span id="code-hint" className="hint">
          It has six digits and shows that it's really you. Nobody from IT will ever ask you for it.
        </span>
        <input
          id="code"
          className="code-input"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          required
          value={code}
          onChange={(e) => setCode(e.target.value)}
          aria-describedby="code-hint"
        />
      </div>
      <div role="alert">{wrong && <Notice kind="bad">{wrong}</Notice>}</div>
      <Problem error={verify.error ?? again.error} />
      <div className="row">
        <button type="submit" className="button primary" disabled={verify.isPending || code.length < 6}>
          Confirm it's me
        </button>
        <button type="button" className="button" onClick={() => again.mutate()} disabled={again.isPending}>
          Send a new code
        </button>
      </div>
      <p role="status" className="muted">
        {NEW_CODE[again.data?.result ?? ""]}
      </p>
    </form>
  );
}

function Reply({ id, answered }: { id: number; answered: boolean }) {
  const send = useSend<Schemas["NewMessage"]>(`/tickets/${id}/messages`);
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<File_[]>([]);
  const [broken, setBroken] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    send.mutate({ body, attachments: files });
  };
  return (
    <form className="panel" onSubmit={submit}>
      {answered && !broken && (
        <div className="stack tight">
          <h2>Did this solve it?</h2>
          <div className="row">
            <button
              type="button"
              className="button primary"
              disabled={send.isPending}
              onClick={() => send.mutate({ body: "Thanks, it works now.", attachments: [] })}
            >
              Yes, it works
            </button>
            <button
              type="button"
              className="button"
              onClick={() => {
                setBroken(true);
                box.current?.focus();
              }}
            >
              No, not yet
            </button>
          </div>
        </div>
      )}
      <div className="field">
        <label htmlFor="reply">
          {broken ? "What happens now? A technician will read this." : "Write a reply"}
        </label>
        <textarea
          ref={box}
          id="reply"
          required
          maxLength={20000}
          value={body}
          onChange={(e) => setBody(e.target.value)}
        />
      </div>
      <Attach id="reply-files" onChange={setFiles} />
      <Problem error={send.error} />
      <div>
        <button type="submit" className="button" disabled={send.isPending}>
          Send reply
        </button>
      </div>
    </form>
  );
}

function Phone({ name }: { name: string }) {
  const messages = useApi<Schemas["PhoneMessage"][]>("/phone", 2000);
  return (
    <aside className="stack tight" aria-labelledby="phone">
      <h2 id="phone">{name.split(" ")[0]}'s phone</h2>
      <p className="muted small">
        Part of the demo. It stands in for the phone number in the staff directory, so codes never appear in
        the ticket.
      </p>
      <div className="phone">
        {messages.data?.length ? (
          <ul>
            {messages.data.map((m) => (
              <li key={m.id}>
                {m.body}
                <div className="muted small">{ago(m.sent_at)}</div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted small">No text messages yet.</p>
        )}
      </div>
    </aside>
  );
}
