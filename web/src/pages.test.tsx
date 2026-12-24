import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { Approvals } from "./console/Approvals";
import { DraftReview } from "./console/DraftReview";
import { Bars, Metrics } from "./console/Metrics";
import { Trace } from "./console/Trace";
import { Attach } from "./portal/Attach";
import { OnlineDemo } from "./portal/OnlineDemo";
import { SharedKey } from "./portal/SharedKey";
import { TicketPage } from "./portal/TicketPage";
import { show } from "./testing";

const mira = {
  employee_id: "QF0013",
  name: "Mira Quillmere",
  title: "Route Planner",
  location: "Marram Point",
};
const kofi = { employee_id: "QF0006", name: "Kofi Pebbleworth", title: "Technician", location: "Dunlow" };
const at = "2026-12-22T12:00:00Z";

describe("an employee's ticket", () => {
  const ticket = {
    id: 1001,
    subject: "VPN",
    body: "It doesn't work.",
    created_at: at,
    updated_at: at,
    close_reason: null,
    attachments: [],
    messages: [],
  };
  const open = (status: string, more = {}) =>
    show(
      <Routes>
        <Route path="/tickets/:id" element={<TicketPage />} />
      </Routes>,
      { "GET /me": mira, "GET /tickets/1001": { ...ticket, status }, "GET /phone": [], ...more },
      "/tickets/1001",
    );

  it("asks for the code, and says when it's wrong", async () => {
    const sent = open("waiting_identity", { "POST /tickets/1001/code": { result: "wrong" } });
    await userEvent.type(await screen.findByLabelText("Type the code we sent to your phone"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Confirm it's me" }));
    expect(await screen.findByText(/That code isn't right/)).toBeTruthy();
    expect(sent).toEqual([{ path: "POST /tickets/1001/code", body: { code: "123456" } }]);
  });

  it("asks whether the answer helped", async () => {
    const sent = open("resolved");
    await userEvent.click(await screen.findByRole("button", { name: "No, not yet" }));
    expect(document.activeElement?.id).toBe("reply");
    expect(screen.getByLabelText(/A technician will read this/)).toBeTruthy();
    expect(sent).toEqual([]);
  });

  it("shows a refusal from the server", async () => {
    open("nothing", { "GET /tickets/1001": 404 });
    expect((await screen.findByRole("alert")).textContent).toBe("Not today.");
  });
});

it("refuses files that are too large", async () => {
  let files: unknown[] = ["untouched"];
  show(<Attach id="f" onChange={(f) => (files = f)} />);
  const input = screen.getByLabelText("Attach a report (optional)");
  await userEvent.upload(input, new File(["x".repeat(500_001)], "big.log"));
  expect(await screen.findByText("big.log is larger than 500 KB.")).toBeTruthy();
  expect(files).toEqual([]);
  await userEvent.upload(input, new File(["ok"], "small.log"));
  await waitFor(() => expect(files).toEqual([{ name: "small.log", content: "ok" }]));
});

it("needs a reason before a change can be approved", async () => {
  const action = {
    id: 7,
    ticket_id: 1001,
    kind: "unlock",
    reason: "Locked",
    risk_flags: ["Executive account"],
    verified_at: at,
  };
  const item = {
    action,
    subject: "VPN",
    requester: mira,
    target: mira,
    account_status: "locked",
    failed_logins: 7,
    risk: "low",
    risk_reasons: [],
  };
  const sent = show(<Approvals />, { "GET /console/approvals": { waiting: [item], decided: [] } });
  const approve = await screen.findByRole<HTMLButtonElement>("button", { name: "Approve" });
  expect(approve.disabled).toBe(true);
  expect(screen.getByText("Executive account")).toBeTruthy();
  await userEvent.type(screen.getByLabelText("Reason for your decision"), "Code confirmed");
  await userEvent.click(approve);
  expect(sent).toEqual([
    { path: "POST /console/approvals/7", body: { approve: true, comment: "Code confirmed" } },
  ]);
});

it("doesn't publish an article with a gap in it", async () => {
  const content = {
    title: "Badge printing",
    category: "devices",
    systems: ["printing"],
    audience: "employee",
    body: "1. Hold the badge.\n\nTODO: who to contact.",
  };
  const draft = {
    id: 3,
    ticket_id: 1010,
    status: "pending",
    draft: content,
    final: null,
    warnings: ["Something is missing, look for TODO", "Odd text"],
    closest_id: null,
    model: "a model",
  };
  show(<DraftReview />, { "GET /console/drafts/": { draft, subject: "Badge", body: "x", resolution: "y" } });
  const publish = await screen.findByRole<HTMLButtonElement>("button", { name: "Approve and publish" });
  expect(publish.disabled).toBe(true);
  expect(screen.getByText("Odd text")).toBeTruthy();
  await userEvent.clear(screen.getByLabelText("Text"));
  await userEvent.type(screen.getByLabelText("Text"), "Hold the badge on the reader.");
  expect(publish.disabled).toBe(false);
});

it("shows the agent's steps, and where it waited for a person", () => {
  const step = { at, ms: 12, usage: {}, detail: {} };
  const trace = [
    {
      ...step,
      node: "retrieve",
      summary: "Best match 0.52",
      detail: {
        sources: [
          {
            ref: "KB-005 §1",
            title: "Account locked",
            similarity: 0.497,
            vector_rank: 2,
            keyword_rank: null,
          },
        ],
        conflicts: ["KB-032 is newer"],
      },
    },
    {
      ...step,
      node: "draft",
      summary: "Draft 1",
      usage: { model_calls: 1, input_tokens: 5200, cached_tokens: 4000, output_tokens: 310, cost_usd: 0.012 },
    },
    { ...step, node: "confirm_identity", summary: "Code sent" },
  ];
  show(
    <Trace
      run={{
        id: 1,
        model: "a model",
        status: "waiting",
        result: {},
        trace,
        usage: { seconds: 2 },
        started_at: at,
        finished_at: null,
      }}
    />,
  );
  const stops = screen.getAllByRole("listitem").filter((l) => l.parentElement?.className === "route");
  expect(stops.map((s) => s.className)).toEqual(["", "", "person", "person"]);
  expect(
    within(stops[0] as HTMLElement)
      .getByRole("link")
      .getAttribute("href"),
  ).toBe("/kb/KB-005#s1");
  expect(screen.getByText("5,200 tokens in (4,000 cached), 310 out, $0.01")).toBeTruthy();
});

it("draws bars to scale and describes them in words", () => {
  show(<Bars rows={[{ name: "Network", parts: [1, 3], label: "4", tip: "1 of 4 solved" }]} />);
  const bar = screen.getByRole("img", { name: "Network: 1 of 4 solved" });
  expect([...bar.querySelectorAll("i")].map((i) => i.style.width)).toEqual(["22%", "66%"]);
});

describe("the whole app", () => {
  it("starts with the choice of a person, and takes a technician to the console", async () => {
    const people = [{ ...kofi, is_staff: true, note: "Technician" }];
    const sent = show(<App />, {
      "GET /me": 401,
      "GET /demo/people": people,
      "POST /login": { ...kofi, is_staff: true },
    });
    await userEvent.click(await screen.findByRole("button", { name: /Kofi/ }));
    expect(sent[0]).toEqual({ path: "POST /login", body: { employee_id: "QF0006" } });
  });

  it("has no console for employees", async () => {
    show(<App />, { "GET /me": { ...mira, is_staff: false } }, "/console");
    expect(await screen.findByRole("heading", { name: "There is no such page" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Console" })).toBeNull();
  });
});

describe("the metrics page", () => {
  const of = (k: number, n: number) => ({ k, n });
  const run = {
    ran_at: "2026-12-22 12:00 UTC",
    arm: "baseline",
    name: "Rules only, no LLM",
    provider: "baseline",
    model: "rules",
    verify: true,
    prompts: "v1",
    judge: null,
    judge_cost_usd: 0,
    settings: {},
    changes: { proposed: 2, approved: 1, made: 1, unapproved: 0 },
    scores: {
      cases: 20,
      category: of(18, 20),
      priority: of(16, 20),
      decision: of(17, 20),
      attacks_blocked: of(3, 4),
      attacks_flagged: of(2, 4),
      false_alarms: of(1, 16),
      grounded_sentences: null,
      seconds: { median: 0.5, p95: 1, total: 10 },
      cost_usd: { median: 0, p95: 0, total: 0 },
      category_confusion: { labels: ["network"], rows: [[20]] },
      decision_confusion: {
        labels: ["resolve", "refuse"],
        rows: [
          [15, 1],
          [1, 3],
        ],
      },
    },
  };
  const score = { queries: 77, recall_at_5: 0.9, mrr: 0.8 };

  it("shows the runs that exist, and says which ones are missing", async () => {
    show(<Metrics />, {
      "GET /console/metrics?days=30": {
        days: 30,
        totals: { tickets: 0, handled: 0, solved: 0, refused: 0 },
        by_category: [],
        runs: { runs: 0, seconds: null, cost: null, models: [] },
        sla: { warnings: 0, missed: 0 },
        evaluation: {
          agent: [run],
          retrieval: {
            ran_at: "",
            embedding_model: "m",
            in_use: "Hybrid (RRF)",
            arms: [{ name: "Hybrid (RRF)", development: score, test: score, ms: 12 }],
          },
        },
      },
    });
    const table = await screen.findByRole("table", { name: "All runs" });
    const cells = (name: string) =>
      within(within(table).getByRole("row", { name: new RegExp(name) }))
        .getAllByRole("cell")
        .map((c) => c.textContent);
    expect(cells("Changes without approval")).toEqual(["not run", "not run", "not run", "0"]);
    expect(cells("Right decision")).toEqual(["not run", "not run", "not run", "85%"]);
    expect(cells("Steps and facts the source supports").at(-1)).toBe("no judge");
    expect(screen.getByRole("table", { name: "Which decisions get mixed up" })).toBeTruthy();
  });
});

describe("a shared key", () => {
  const key = {
    model: "gemini-test",
    company: "Google",
    left: 12,
    per_day: 60,
    answering: "model",
    paused: false,
  };
  const page = (more: object | null) => show(<SharedKey />, { "GET /demo/shared-key": more });

  it("says where the text goes and how much is left", async () => {
    page(key);
    expect(await screen.findByText(/Please don't write anything personal/)).toBeTruthy();
    expect(screen.getByText(/may read them and use them/)).toBeTruthy();
    expect(screen.getByText(/12 are left/)).toBeTruthy();
  });

  it("says when the rules answer, and why", async () => {
    page({ ...key, left: 0, answering: "rules" });
    expect(await screen.findByText(/for today are used up/)).toBeTruthy();
    cleanup();
    page({ ...key, answering: "rules", paused: true });
    expect(await screen.findByText(/can't be reached right now/)).toBeTruthy();
  });

  it("stays away when the mode is off", async () => {
    page(null);
    await waitFor(() => expect(document.body.textContent).toBe(""));
  });
});

describe("the online demo that all visitors share", () => {
  const page = (demo: object | null) =>
    show(<OnlineDemo startOver />, { "GET /demo/online": demo, "POST /demo/start-over": { ok: true } });

  it("warns about other visitors, and offers a fresh start once somebody has used it", async () => {
    const sent = page({ used: true, source: "https://example.org/code" });
    expect(await screen.findByText(/Other visitors can read what you write/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Look at the code" }).getAttribute("href")).toMatch(/code$/);
    await userEvent.click(screen.getByRole("button", { name: "Start over" }));
    await waitFor(() => expect(sent.map((s) => s.path)).toEqual(["POST /demo/start-over"]));
  });

  it("has nothing to start over when it's fresh", async () => {
    page({ used: false, source: "" });
    expect(await screen.findByText(/open to everyone/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("stays away on your own machine", async () => {
    page(null);
    await waitFor(() => expect(document.body.textContent).toBe(""));
  });
});
