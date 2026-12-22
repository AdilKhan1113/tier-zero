import { CircleAlert, CircleCheck, Info, type LucideIcon, TriangleAlert } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import type { ApiError } from "../api/client";

export function useTitle(title: string) {
  useEffect(() => {
    document.title = `${title} - Tier Zero`;
  }, [title]);
}

type Kind = "info" | "good" | "warn" | "bad";
const ICONS: Record<Kind, LucideIcon> = {
  info: Info,
  good: CircleCheck,
  warn: TriangleAlert,
  bad: CircleAlert,
};

export function Notice({ kind = "info", children }: { kind?: Kind; children: ReactNode }) {
  const Icon = ICONS[kind];
  return (
    <div className={`notice ${kind}`}>
      <Icon size={18} aria-hidden />
      <div className="stack tight">{children}</div>
    </div>
  );
}

export function Problem({ error }: { error: ApiError | null }) {
  if (!error) return null;
  return (
    <div role="alert">
      <Notice kind="bad">
        <p>{error.message}</p>
      </Notice>
    </div>
  );
}

/** Shows the content once it has arrived. A refresh keeps what is on the page. */
export function Loaded<T>({
  query,
  children,
}: {
  query: { data: T | undefined; error: ApiError | null };
  children: (data: T) => ReactNode;
}) {
  if (query.data !== undefined) return children(query.data);
  if (query.error) return <Problem error={query.error} />;
  return (
    <p className="muted" role="status">
      Loading…
    </p>
  );
}
