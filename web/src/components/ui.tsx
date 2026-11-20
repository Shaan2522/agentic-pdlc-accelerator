import type { ReactNode } from "react";
import { ApiError } from "../api/client";

const STATUS_STYLES: Record<string, string> = {
  green: "bg-emerald-100 text-emerald-800 ring-emerald-600/20 dark:bg-emerald-950 dark:text-emerald-300",
  amber: "bg-amber-100 text-amber-900 ring-amber-600/20 dark:bg-amber-950 dark:text-amber-300",
  red: "bg-red-100 text-red-800 ring-red-600/20 dark:bg-red-950 dark:text-red-300",
};
const STATUS_ICON: Record<string, string> = { green: "●", amber: "◐", red: "▲" };

export function StatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold uppercase ring-1 ring-inset ${
        STATUS_STYLES[s] ?? "bg-slate-100 text-slate-700 ring-slate-400/20"
      }`}
    >
      <span aria-hidden>{STATUS_ICON[s] ?? "○"}</span>
      {s}
    </span>
  );
}

const LINK_STYLES: Record<string, string> = {
  verified: "bg-emerald-50 text-emerald-700 ring-emerald-600/30 dark:bg-emerald-950 dark:text-emerald-300",
  confirmed: "bg-sky-50 text-sky-700 ring-sky-600/30 dark:bg-sky-950 dark:text-sky-300",
  proposed: "bg-violet-50 text-violet-700 ring-violet-600/30 border-dashed dark:bg-violet-950 dark:text-violet-300",
  rejected: "bg-slate-100 text-slate-500 ring-slate-400/30 line-through dark:bg-slate-800",
  stale: "bg-orange-50 text-orange-700 ring-orange-600/30 dark:bg-orange-950 dark:text-orange-300",
};

/** Link trust level. Proposed (AI/rule) links are visually distinct from verified evidence. */
export function LinkBadge({ status, source }: { status: string; source?: string | null }) {
  return (
    <span
      title={source ? `link source: ${source}` : undefined}
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset ${
        LINK_STYLES[status] ?? "bg-slate-100 text-slate-600 ring-slate-400/30"
      }`}
    >
      {status}
      {source && status === "proposed" ? ` · ${source}` : ""}
    </span>
  );
}

const OUTCOME_STYLES: Record<string, string> = {
  passed: "text-emerald-700 dark:text-emerald-400",
  failed: "text-red-700 dark:text-red-400",
  error: "text-red-700 dark:text-red-400",
  skipped: "text-amber-700 dark:text-amber-400",
};

export function Outcome({ outcome }: { outcome: string }) {
  const icon = { passed: "✓", failed: "✗", error: "✗", skipped: "–" }[outcome] ?? "○";
  return (
    <span className={`font-medium ${OUTCOME_STYLES[outcome] ?? "text-slate-500"}`}>
      {icon} {outcome}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const style =
    {
      critical: "bg-red-600 text-white",
      high: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
      medium: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-300",
      low: "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
      info: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300",
    }[severity] ?? "bg-slate-200 text-slate-700";
  return <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold uppercase ${style}`}>{severity}</span>;
}

export function Pill({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "brand" | "violet" }) {
  const style = {
    slate: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
    brand: "bg-brand-50 text-brand-600 dark:bg-slate-800 dark:text-sky-300",
    violet: "bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300",
  }[tone];
  return <span className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${style}`}>{children}</span>;
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-sm text-slate-500" role="status">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-brand-500" />
      {label}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  const msg = error instanceof ApiError ? `${error.status}: ${error.message}` : String(error);
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
      {msg}
    </div>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "red" | "amber" | "green" }) {
  const toneCls = tone === "red" ? "text-red-700 dark:text-red-400" : tone === "amber" ? "text-amber-700 dark:text-amber-400" : tone === "green" ? "text-emerald-700 dark:text-emerald-400" : "";
  return (
    <div className="card p-4">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${toneCls}`}>{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">{hint}</div>}
    </div>
  );
}

export function Bar({ parts }: { parts: { value: number; className: string; label: string }[] }) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1;
  return (
    <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800" role="img"
      aria-label={parts.map((p) => `${p.label}: ${p.value}`).join(", ")}>
      {parts.map((p) => (
        <div key={p.label} className={p.className} style={{ width: `${(100 * p.value) / total}%` }} title={`${p.label}: ${p.value}`} />
      ))}
    </div>
  );
}
