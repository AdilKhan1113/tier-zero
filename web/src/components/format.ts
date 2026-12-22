import type { Schemas } from "../api/client";

const dateTime = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });

export const formatTime = (iso: string) => dateTime.format(new Date(iso));
export const formatDay = (iso: string) => day.format(new Date(iso));
export const percent = (x: number, digits = 0) => `${(x * 100).toFixed(digits)}%`;

/** "2 h 10 min", "3 days". Never negative. */
export function duration(ms: number): string {
  const minutes = Math.floor(Math.abs(ms) / 60_000);
  if (minutes < 1) return "less than a minute";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "1 day" : `${days} days`;
}

export const ago = (iso: string, now = Date.now()) => {
  const ms = now - new Date(iso).getTime();
  return ms < 60_000 ? "just now" : `${duration(ms)} ago`;
};

export function seconds(s: number): string {
  if (s < 1) return `${Math.round(s * 1000)} ms`;
  return s < 90 ? `${s.toFixed(1)} s` : `${Math.round(s / 60)} min`;
}

export const dollars = (x: number) => (x === 0 ? "$0" : x < 0.01 ? `$${x.toFixed(4)}` : `$${x.toFixed(2)}`);

export const ARTICLE_TOPICS = {
  accounts: "Accounts",
  networking: "Network",
  devices: "Devices",
  m365: "Microsoft 365",
  security: "Security",
  policies: "Policies",
} satisfies Record<Schemas["DraftContent"]["category"], string>;
const TOPICS: Record<string, string> = { ...ARTICLE_TOPICS, network: "Network", general: "General" };
export const category = (name: string | null | undefined) =>
  name ? (TOPICS[name] ?? name) : "Not yet known";

/** "1 warning", "2 warnings" */
export const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
export const token = (id: number) => `TZ-${id}`;
