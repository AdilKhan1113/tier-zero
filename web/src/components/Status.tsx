import {
  AlarmClock,
  Check,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CirclePause,
  Clock3,
  KeyRound,
  type LucideIcon,
  MessageCircleQuestion,
  ShieldAlert,
  ShieldQuestion,
  UserRound,
} from "lucide-react";
import type { ReactNode } from "react";
import type { Schemas } from "../api/client";
import { duration, formatTime } from "./format";

type Tone = "" | "good" | "warn" | "bad";
type Label = [LucideIcon, string, Tone];

/** Every badge has an icon and words, so the colour is never the only sign. */
export function Badge({
  icon: Icon,
  tone = "",
  children,
}: {
  icon: LucideIcon;
  tone?: Tone;
  children: ReactNode;
}) {
  return (
    <span className={`badge ${tone}`}>
      <Icon size={16} aria-hidden />
      {children}
    </span>
  );
}

const WAITING: Label = [CircleDashed, "Being looked at", ""];
const EMPLOYEE: Record<string, Label> = {
  new: WAITING,
  working: WAITING,
  waiting_identity: [KeyRound, "Needs your code", "warn"],
  waiting_approval: [Clock3, "Waiting for IT to approve", ""],
  waiting_employee: [MessageCircleQuestion, "Waiting for your answer", "warn"],
  with_technician: [UserRound, "With a technician", ""],
  resolved: [CircleCheck, "Answered", "good"],
  closed: [Check, "Closed", ""],
};
const STAFF: Record<string, Label> = {
  new: [CircleDashed, "New", ""],
  working: [CircleDashed, "Agent working", ""],
  waiting_identity: [KeyRound, "Waiting for code", ""],
  waiting_approval: [ShieldQuestion, "Needs approval", "warn"],
  waiting_employee: [MessageCircleQuestion, "Waiting for employee", ""],
  with_technician: [UserRound, "Needs a technician", "warn"],
  resolved: [CircleCheck, "Resolved", "good"],
  closed: [Check, "Closed", ""],
};

export function StatusBadge({ status, staff = false }: { status: string; staff?: boolean }) {
  const [icon, text, tone] = (staff ? STAFF : EMPLOYEE)[status] ?? WAITING;
  return (
    <Badge icon={icon} tone={tone}>
      {text}
    </Badge>
  );
}

export function RiskBadge({ risk }: { risk: string }) {
  if (risk === "low") return null;
  return (
    <Badge icon={ShieldAlert} tone={risk === "high" ? "bad" : "warn"}>
      {risk === "high" ? "Possible manipulation" : "Look twice"}
    </Badge>
  );
}

const TARGET: Record<string, string> = { respond: "First reply", resolve: "Solution" };

export function SlaClock({ clock, now = Date.now() }: { clock: Schemas["Clock"]; now?: number }) {
  const target = TARGET[clock.target] ?? clock.target;
  const due = clock.due_at ? new Date(clock.due_at).getTime() - now : null;
  const parts: Record<string, Label> = {
    met: [CircleCheck, `${target} on time`, "good"],
    paused: [CirclePause, `${target}: paused`, ""],
    breached: [
      CircleAlert,
      due === null ? `${target} late` : `${target} late${-due < 60_000 ? "" : ` by ${duration(due)}`}`,
      "bad",
    ],
    warning: [AlarmClock, `${target} due in ${duration(due ?? 0)}`, "warn"],
    running: [Clock3, `${target} due in ${duration(due ?? 0)}`, ""],
  };
  const [icon, text, tone] = parts[clock.state] ?? [Clock3, target, ""];
  const live = clock.state === "running" || clock.state === "warning";
  return (
    <div title={clock.due_at ? `Due ${formatTime(clock.due_at)}` : undefined}>
      <Badge icon={icon} tone={tone}>
        {text}
      </Badge>
      {live && (
        <div className={`meter ${tone}`} aria-hidden>
          <i style={{ width: `${Math.min(clock.used, 1) * 100}%` }} />
        </div>
      )}
    </div>
  );
}
