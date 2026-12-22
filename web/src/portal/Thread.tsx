import type { Schemas } from "../api/client";
import { formatTime } from "../components/format";
import { PlainText } from "../components/Text";

type Props = {
  first: { name: string; body: string; at: string };
  messages: Schemas["MessageOut"][];
  own: string;
};

export function Thread({ first, messages, own }: Props) {
  const all = [
    { id: 0, name: first.name, body: first.body, created_at: first.at, author: "employee", internal: false },
    ...messages,
  ];
  return (
    <ol className="thread" aria-label="Conversation">
      {all.map((m) => (
        <li key={m.id} className={`message ${m.author === own ? "own" : ""} ${m.internal ? "internal" : ""}`}>
          <header>
            <strong>
              {m.name}
              {m.internal && " (internal note, the employee doesn't see it)"}
            </strong>
            <time className="muted" dateTime={m.created_at}>
              {formatTime(m.created_at)}
            </time>
          </header>
          <PlainText text={m.body} />
        </li>
      ))}
    </ol>
  );
}
