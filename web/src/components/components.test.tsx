import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { show } from "../testing";
import { ago, category, count, dollars, duration, seconds } from "./format";
import { SlaClock, StatusBadge } from "./Status";
import { ArticleText, PlainText } from "./Text";

describe("a reply", () => {
  it("shows paragraphs, numbered steps, questions and citations", () => {
    show(<PlainText text={"Hi Mira,\n\n1. Wait. [KB-005 §2]\n2. Sign in.\n\n- Which office?\n\nBye"} />);
    expect(screen.getAllByRole("listitem").map((l) => l.textContent)).toEqual([
      "Wait. KB-005 §2",
      "Sign in.",
      "Which office?",
    ]);
    expect(screen.getByRole("link").getAttribute("href")).toBe("/kb/KB-005#s2");
  });

  it("never turns a ticket's text into HTML", () => {
    show(<PlainText text={'<img src=x onerror="alert(1)"> [KB-1 §x]'} />);
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText(/onerror/)).toBeTruthy();
  });
});

describe("an article", () => {
  it("links to other articles, but shows any other address as text", () => {
    show(
      <ArticleText
        text={
          "See [this](KB-005) or [the login page](https://evil.example/x). ![logo](https://evil.example/i)"
        }
      />,
    );
    expect(screen.getAllByRole("link").map((l) => l.getAttribute("href"))).toEqual(["/kb/KB-005"]);
    expect(screen.getByText(/https:\/\/evil.example\/x/)).toBeTruthy();
    expect(document.querySelector("img")).toBeNull();
  });
});

describe("deadlines", () => {
  const now = Date.parse("2026-12-22T12:00:00Z");
  const clock = (state: string, due_at: string | null, target = "respond") => ({
    target,
    state,
    used: 0.8,
    due_at,
  });
  it.each([
    [clock("running", "2026-12-22T14:30:00Z"), "First reply due in 2 h 30 min"],
    [clock("warning", "2026-12-22T12:20:00Z", "resolve"), "Solution due in 20 min"],
    [clock("breached", "2026-12-22T09:00:00Z"), "First reply late by 3 h"],
    [clock("breached", "2026-12-22T11:59:40Z"), "First reply late"],
    [clock("paused", null, "resolve"), "Solution: paused"],
    [clock("met", "2026-12-22T14:30:00Z"), "First reply on time"],
  ])("%o", (c, text) => {
    render(<SlaClock clock={c} now={now} />);
    expect(screen.getByText(text)).toBeTruthy();
  });
});

it("tells employees and technicians different things about the same status", () => {
  render(<StatusBadge status="waiting_approval" />);
  render(<StatusBadge status="waiting_approval" staff />);
  expect(screen.getByText("Waiting for IT to approve")).toBeTruthy();
  expect(screen.getByText("Needs approval")).toBeTruthy();
});

it("writes numbers the way people read them", () => {
  expect(duration(45_000)).toBe("less than a minute");
  expect(duration(26 * 3_600_000)).toBe("1 day");
  expect(ago("2026-12-22T10:00:00Z", Date.parse("2026-12-22T12:05:00Z"))).toBe("2 h 5 min ago");
  expect([seconds(0.031), seconds(12.34), seconds(300)]).toEqual(["31 ms", "12.3 s", "5 min"]);
  expect([dollars(0), dollars(0.0042), dollars(1.5)]).toEqual(["$0", "$0.0042", "$1.50"]);
  expect([count(1, "warning"), count(2, "warning")]).toEqual(["1 warning", "2 warnings"]);
  expect([category("networking"), category("network"), category(null)]).toEqual([
    "Network",
    "Network",
    "Not yet known",
  ]);
});
