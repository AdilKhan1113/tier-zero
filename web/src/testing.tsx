import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

type Answers = Record<string, unknown>;
export type Sent = { path: string; body: unknown };

/** Render with a server that answers from a table: "GET /me" -> the answer. A number is an error status. */
export function show(ui: ReactNode, answers: Answers = {}, path = "/"): Sent[] {
  const sent: Sent[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const route = `${init.method} ${url.replace("/api", "")}`;
    if (init.method === "POST") sent.push({ path: route, body: JSON.parse(String(init.body)) });
    const answer = answers[route];
    const failed = typeof answer === "number";
    return new Response(
      JSON.stringify(failed ? { detail: "Not today." } : answer === undefined ? {} : answer),
      {
        status: failed ? answer : 200,
      },
    );
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
  return sent;
}
