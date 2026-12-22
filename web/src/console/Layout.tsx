import {
  BookOpenCheck,
  ChartNoAxesColumn,
  Inbox,
  type LucideIcon,
  ShieldCheck,
  ToggleRight,
} from "lucide-react";
import { NavLink, Outlet } from "react-router";
import { type Schemas, useApi } from "../api/client";

function Item({
  to,
  icon: Icon,
  label,
  count = 0,
}: {
  to: string;
  icon: LucideIcon;
  label: string;
  count?: number;
}) {
  return (
    <NavLink to={to} end={to === "/console"}>
      <Icon size={18} aria-hidden />
      {label}
      {count > 0 && (
        <span className="count">
          {count}
          <span className="sr"> waiting</span>
        </span>
      )}
    </NavLink>
  );
}

export function ConsoleLayout() {
  const approvals = useApi<{ waiting: unknown[] }>("/console/approvals", 3000);
  const knowledge = useApi<Schemas["Knowledge"]>("/console/knowledge", 10000);
  const review =
    (knowledge.data?.articles.filter((a) => a.flagged).length ?? 0) +
    (knowledge.data?.drafts.filter((d) => d.status === "pending").length ?? 0);
  return (
    <div className="console">
      <nav aria-label="Console">
        <Item to="/console" icon={Inbox} label="Tickets" />
        <Item
          to="/console/approvals"
          icon={ShieldCheck}
          label="Approvals"
          count={approvals.data?.waiting.length}
        />
        <Item to="/console/knowledge" icon={BookOpenCheck} label="Knowledge" count={review} />
        <Item to="/console/metrics" icon={ChartNoAxesColumn} label="Metrics" />
        <Item to="/console/automations" icon={ToggleRight} label="Automations" />
      </nav>
      <Outlet />
    </div>
  );
}
