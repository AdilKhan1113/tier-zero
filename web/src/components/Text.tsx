import { Fragment, type ReactNode } from "react";
import Markdown from "react-markdown";
import { Link } from "react-router";

const CITATION = /\[(KB-\d+) §(\d+)\]/g;

/** Turn "[KB-005 §2]" into a link to that section. */
export function withCitations(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  let end = 0;
  for (const match of text.matchAll(CITATION)) {
    const [whole, article, section] = match;
    parts.push(text.slice(end, match.index));
    parts.push(
      <Link key={match.index} className="cite" to={`/kb/${article}#s${section}`}>
        {article} §{section}
      </Link>,
    );
    end = match.index + whole.length;
  }
  parts.push(text.slice(end));
  return parts;
}

const NUMBERED = /^(\d+)\. (.*)$/;
const BULLET = /^- (.*)$/;

/** Plain text from a ticket or a reply: paragraphs, numbered steps, questions and citations. Never HTML. */
export function PlainText({ text }: { text: string }) {
  return (
    <div className="prose">
      {text
        .trim()
        .split(/\n{2,}/)
        .map((block, i) => {
          const lines = block.split("\n");
          const steps = lines.map((l) => l.match(NUMBERED));
          const bullets = lines.map((l) => l.match(BULLET));
          const key = `${i}-${block.length}`;
          if (steps.every((s) => s)) {
            return (
              <ol key={key} start={Number(steps[0]?.[1])}>
                {steps.map((s) => (
                  <li key={s?.[1]}>{withCitations(s?.[2] ?? "")}</li>
                ))}
              </ol>
            );
          }
          if (bullets.every((b) => b)) {
            return (
              <ul key={key}>
                {bullets.map((b) => (
                  <li key={b?.[1]}>{withCitations(b?.[1] ?? "")}</li>
                ))}
              </ul>
            );
          }
          return (
            <p key={key}>
              {lines.map((line, n) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: lines of a finished text never move
                <Fragment key={n}>
                  {n > 0 && <br />}
                  {withCitations(line)}
                </Fragment>
              ))}
            </p>
          );
        })}
    </div>
  );
}

/** Article text. Links to other articles work. Any other address is shown as text, so nobody clicks it by accident. */
export function ArticleText({ text }: { text: string }) {
  return (
    <div className="prose">
      <Markdown
        components={{
          a: ({ href, children }) =>
            href && /^KB-\d+$/.test(href) ? (
              <Link to={`/kb/${href}`}>{children}</Link>
            ) : (
              <span>
                {children}
                {href && String(children) !== href ? ` (${href})` : ""}
              </span>
            ),
          img: ({ alt }) => <span>{alt}</span>,
          h1: ({ children }) => <h2>{children}</h2>,
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
