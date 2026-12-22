import { ChevronRight } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { type Schemas, useApi, useSend } from "../api/client";
import { Loaded, Notice, Problem, useTitle } from "../components/Page";
import { OnlineDemo } from "./OnlineDemo";
import { SharedKey } from "./SharedKey";

export function SignIn() {
  useTitle("Sign in");
  const people = useApi<Schemas["DemoPerson"][]>("/demo/people");
  const navigate = useNavigate();
  const { pathname } = useLocation();
  // A link from an email leads to a ticket. Keep it, and otherwise start on the page that fits the person.
  const login = useSend<{ employee_id: string }, Schemas["PersonOut"]>(
    "/login",
    (person) => pathname === "/" && person.is_staff && navigate("/console"),
  );
  const [id, setId] = useState("");
  const other = (e: FormEvent) => {
    e.preventDefault();
    login.mutate({ employee_id: id });
  };
  return (
    <main id="main" className="page" style={{ maxWidth: "40rem" }}>
      <div className="stack tight">
        <h1>Who are you today?</h1>
        <p className="muted">
          This is a demo with invented people, so there are no passwords. Pick someone to see the help desk
          through their eyes.
        </p>
      </div>
      <OnlineDemo startOver />
      <SharedKey />
      <Problem error={login.error} />
      <Loaded query={people}>
        {(list) => (
          <ul className="people">
            {list.map((p) => (
              <li key={p.employee_id}>
                <button type="button" onClick={() => login.mutate({ employee_id: p.employee_id })}>
                  <span>
                    <strong>{p.name}</strong>, {p.title}
                  </span>
                  <span className="muted small">{p.note}</span>
                  <ChevronRight size={20} aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Loaded>
      <form className="row" onSubmit={other} style={{ alignItems: "end" }}>
        <div className="field">
          <label htmlFor="id">Someone else</label>
          <input id="id" value={id} onChange={(e) => setId(e.target.value)} placeholder="QF0142" />
        </div>
        <button type="submit" className="button" disabled={!id.trim()}>
          Sign in
        </button>
      </form>
      <Notice>
        <p>The directory has 400 invented employees, from QF0001 to QF0400.</p>
      </Notice>
    </main>
  );
}
