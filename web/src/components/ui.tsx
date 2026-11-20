import {
  CheckCircle,
  Circle,
  CircleHalf,
  MinusCircle,
  Warning,
  WarningCircle,
  XCircle,
  type Icon,
} from "@phosphor-icons/react";
import { useEffect, type ReactNode } from "react";
import { ApiError } from "../api/client";

// Status is always icon + text + colour (never colour alone).
const STATUS: Record<string, { cls: string; icon: Icon; label: string }> = {
  green: { cls: "bg-emerald-50 text-emerald-800 ring-emerald-600/25 dark:bg-emerald-950 dark:text-emerald-300", icon: CheckCircle, label: "Green" },
  amber: { cls: "bg-amber-50 text-amber-900 ring-amber-600/30 dark:bg-amber-950 dark:text-amber-300", icon: CircleHalf, label: "Amber" },
  red: { cls: "bg-red-50 text-red-800 ring-red-600/25 dark:bg-red-950 dark:text-red-300", icon: WarningCircle, label: "Red" },
};

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS[status.toLowerCase()] ?? { cls: "bg-muted text-muted-foreground ring-border", icon: Circle, label: status };
  const I = s.icon;
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${s.cls}`}>
      <I size={13} weight="fill" aria-hidden />
      {s.label}
    </span>
  );
}

const LINK: Record<string, string> = {
  verified: "bg-emerald-50 text-emerald-800 ring-emerald-600/30 dark:bg-emerald-950 dark:text-emerald-300",
  confirmed: "bg-sky-50 text-sky-800 ring-sky-600/30 dark:bg-sky-950 dark:text-sky-300",
  proposed: "bg-violet-50 text-violet-800 ring-violet-600/40 ring-dashed dark:bg-violet-950 dark:text-violet-300",
  rejected: "bg-muted text-muted-foreground ring-border line-through",
  stale: "bg-orange-50 text-orange-800 ring-orange-600/30 dark:bg-orange-950 dark:text-orange-300",
};

/** Trust level of a link. Proposed (AI / rule) links are visually distinct from evidence-backed ones. */
export function LinkBadge({ status, source }: { status: string; source?: string | null }) {
  return (
    <span title={source ? `Link source: ${source}` : undefined}
      className={`inline-flex items-center whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${LINK[status] ?? "bg-muted text-muted-foreground ring-border"}`}>
      {status}
      {source && status === "proposed" ? ` · ${source}` : ""}
    </span>
  );
}

const OUTCOME: Record<string, { cls: string; icon: Icon }> = {
  passed: { cls: "text-emerald-700 dark:text-emerald-400", icon: CheckCircle },
  failed: { cls: "text-red-700 dark:text-red-400", icon: XCircle },
  error: { cls: "text-red-700 dark:text-red-400", icon: XCircle },
  skipped: { cls: "text-amber-700 dark:text-amber-400", icon: MinusCircle },
};

export function Outcome({ outcome }: { outcome: string }) {
  const o = OUTCOME[outcome] ?? { cls: "text-muted-foreground", icon: Circle };
  const I = o.icon;
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap font-semibold ${o.cls}`}>
      <I size={15} weight="fill" aria-hidden />
      {outcome}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const style =
    {
      critical: "bg-red-700 text-white",
      high: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
      medium: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-300",
      low: "bg-muted text-muted-foreground",
      info: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300",
    }[severity] ?? "bg-muted text-muted-foreground";
  return <span className={`whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide ${style}`}>{severity}</span>;
}

export function Pill({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "brand" | "violet" }) {
  const style = {
    slate: "bg-muted text-muted-foreground",
    brand: "bg-primary/10 text-primary",
    violet: "bg-violet-50 text-violet-800 dark:bg-violet-950 dark:text-violet-300",
  }[tone];
  return <span className={`whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] font-semibold ${style}`}>{children}</span>;
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  useEffect(() => { document.title = `${title} · HVE Assurance`; }, [title]);
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold text-foreground">{title}</h1>
        {subtitle && <div className="mt-1 max-w-3xl text-sm text-muted-foreground">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-sm text-muted-foreground" role="status">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-border border-t-secondary" aria-hidden />
      {label}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  const msg = error instanceof ApiError ? `${error.status}: ${error.message}` : String(error);
  return (
    <div role="alert" className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
      <Warning size={18} weight="fill" aria-hidden className="mt-0.5 shrink-0" />
      {msg}
    </div>
  );
}

export function Stat({ label, value, hint, tone, icon: I }: {
  label: string; value: ReactNode; hint?: ReactNode; tone?: "red" | "amber" | "green"; icon?: Icon;
}) {
  const toneCls = tone === "red" ? "text-red-700 dark:text-red-400" : tone === "amber" ? "text-amber-700 dark:text-amber-400" : tone === "green" ? "text-emerald-700 dark:text-emerald-400" : "text-foreground";
  return (
    <div className="card p-4">
      <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        {I && <I size={14} aria-hidden />}
        {label}
      </div>
      <div className={`mt-1 font-heading text-2xl font-semibold tabular-nums ${toneCls}`}>{value}</div>
      {hint && <div className="mt-1 text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}

export function Bar({ parts }: { parts: { value: number; className: string; label: string }[] }) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1;
  return (
    <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-muted" role="img"
      aria-label={parts.map((p) => `${p.label}: ${p.value}`).join(", ")}>
      {parts.map((p) => (
        <div key={p.label} className={p.className} style={{ width: `${(100 * p.value) / total}%` }} title={`${p.label}: ${p.value}`} />
      ))}
    </div>
  );
}

/** Horizontal percentage meter with a visible numeric label (never bar alone). */
export function Meter({ value, label }: { value: number; label: string }) {
  const pct = Math.round(value * 100);
  const tone = pct >= 90 ? "bg-emerald-600" : pct >= 60 ? "bg-amber-500" : "bg-red-600";
  return (
    <div>
      <div className="flex items-baseline justify-between text-sm">
        <span className="text-muted-foreground">{label}</span>
        <span className="font-heading font-semibold tabular-nums">{pct}%</span>
      </div>
      <div className="mt-1 h-2 overflow-hidden rounded-full bg-muted" role="meter" aria-valuemin={0} aria-valuemax={100}
        aria-valuenow={pct} aria-label={label}>
        <div className={`h-full ${tone}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
