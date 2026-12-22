import { Link, NavLink, Route, Routes, useLocation } from "react-router";
import { type Schemas, useMe, useSend } from "./api/client";
import { useTitle } from "./components/Page";
import { Approvals } from "./console/Approvals";
import { Automations } from "./console/Automations";
import { DraftReview } from "./console/DraftReview";
import { Knowledge } from "./console/Knowledge";
import { ConsoleLayout } from "./console/Layout";
import { Metrics } from "./console/Metrics";
import { Queue } from "./console/Queue";
import { TicketView } from "./console/TicketView";
import { ArticlePage } from "./portal/ArticlePage";
import { Home } from "./portal/Home";
import { SignIn } from "./portal/SignIn";
import { TicketPage } from "./portal/TicketPage";

export function App() {
  const me = useMe();
  if (me.isPending) return null;
  return (
    <>
      <a href="#main" className="skip">
        Skip to content
      </a>
      <Top me={me.data} />
      {me.error ? <SignIn /> : <Pages staff={me.data?.is_staff ?? false} />}
      <footer className="fiction">
        Quillhaven Freight is a fictional company. Its people, systems and tickets are invented for this demo.
      </footer>
    </>
  );
}

function Pages({ staff }: { staff: boolean }) {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/tickets/:id" element={<TicketPage />} />
      <Route path="/kb/:id" element={<ArticlePage />} />
      {staff && (
        <Route path="/console" element={<ConsoleLayout />}>
          <Route index element={<Queue />} />
          <Route path="tickets/:id" element={<TicketView />} />
          <Route path="approvals" element={<Approvals />} />
          <Route path="knowledge" element={<Knowledge />} />
          <Route path="knowledge/drafts/:id" element={<DraftReview />} />
          <Route path="metrics" element={<Metrics />} />
          <Route path="automations" element={<Automations />} />
        </Route>
      )}
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}

function NotFound() {
  useTitle("Page not found");
  return (
    <main id="main" className="page">
      <h1>There is no such page</h1>
      <p>
        The address is wrong, or the page belongs to someone else. <Link to="/">Go to your tickets</Link>
      </p>
    </main>
  );
}

function Top({ me }: { me: Schemas["PersonOut"] | undefined }) {
  const logout = useSend("/logout");
  const inConsole = useLocation().pathname.startsWith("/console");
  return (
    <header className="top">
      <Link to={me?.is_staff ? "/console" : "/"} className="logo">
        <img src="/icon.svg" alt="" />
        Tier Zero
      </Link>
      {me && (
        <>
          <nav aria-label="Main">
            {me.is_staff && (
              <Link to="/console" aria-current={inConsole ? "page" : undefined}>
                Console
              </Link>
            )}
            <NavLink to="/" end>
              My tickets
            </NavLink>
          </nav>
          <div className="who">
            <span>{me.name}</span>
            <button
              type="button"
              className="button"
              onClick={() => logout.mutate(undefined, { onSuccess: () => window.location.assign("/") })}
            >
              Switch person
            </button>
          </div>
        </>
      )}
    </header>
  );
}
