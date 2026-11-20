import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { NavLink, Outlet } from "react-router-dom";
import { api } from "../api/client";
import { useProject } from "../project";

const NAV = [
  { to: "/", label: "Dashboard", icon: "▦" },
  { to: "/requirements", label: "Requirements", icon: "≡" },
  { to: "/rtm", label: "Traceability matrix", icon: "⊞" },
  { to: "/graph", label: "Trace graph", icon: "⋔" },
  { to: "/links", label: "Link review", icon: "⇄" },
  { to: "/findings", label: "Findings", icon: "!" },
  { to: "/audit", label: "Audit log", icon: "◷" },
];

function HealthBadge() {
  const { data, isError } = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30_000 });
  if (isError) return <span className="rounded bg-red-100 px-2 py-0.5 text-xs font-medium text-red-800">API offline</span>;
  if (!data) return null;
  const fallback = data.database_fallback;
  return (
    <span
      title={fallback ? "Running on the local SQLite fallback. PostgreSQL is the target system of record." : "Connected to PostgreSQL"}
      className={`rounded px-2 py-0.5 text-xs font-medium ${
        !data.database_ok
          ? "bg-red-100 text-red-800"
          : fallback
            ? "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-300"
            : "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
      }`}
    >
      DB: {data.database_backend}
      {fallback ? " (fallback)" : ""} · LLM: {data.llm_provider}
    </span>
  );
}

export function IngestButton({ primary = false }: { primary?: boolean }) {
  const { projectId } = useProject();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.ingest(projectId!),
    onSuccess: () => qc.invalidateQueries(),
  });
  return (
    <span className="inline-flex items-center gap-2">
      <button className={primary ? "btn-primary" : "btn-ghost"} disabled={!projectId || m.isPending} onClick={() => m.mutate()}>
        {m.isPending ? "Ingesting…" : "↻ Run ingestion"}
      </button>
      {m.isError && <span className="text-xs text-red-700">{String(m.error)}</span>}
    </span>
  );
}

export default function Layout() {
  const { projectId, projects, setProjectId } = useProject();
  const project = projects.find((p) => p.id === projectId);
  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white md:flex dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2 px-5 py-4">
          <img src="/favicon.svg" alt="" className="h-7 w-7" />
          <div>
            <div className="text-sm font-semibold leading-tight">HVE Assurance</div>
            <div className="text-[11px] text-slate-500">Traceability &amp; change impact</div>
          </div>
        </div>
        <nav className="flex flex-col gap-0.5 px-3 py-2" aria-label="Main">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.to === "/"}
              className={({ isActive }) =>
                `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm ${
                  isActive
                    ? "bg-brand-50 font-medium text-brand-600 dark:bg-slate-800 dark:text-sky-300"
                    : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`
              }
            >
              <span className="w-4 text-center text-slate-400" aria-hidden>{n.icon}</span>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto border-t border-slate-200 px-5 py-4 text-[11px] leading-relaxed text-slate-500 dark:border-slate-800">
          AI proposes · deterministic evidence verifies · humans approve
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-4 py-3 sm:px-6 dark:border-slate-800 dark:bg-slate-900">
          <label className="flex items-center gap-2 text-sm">
            <span className="text-slate-500">Project</span>
            <select
              className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900"
              value={projectId ?? ""}
              onChange={(e) => setProjectId(e.target.value)}
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>{p.id}</option>
              ))}
            </select>
          </label>
          {project && <span className="hidden text-sm text-slate-500 lg:inline">{project.name}</span>}
          <div className="ml-auto flex items-center gap-3">
            <HealthBadge />
            <IngestButton />
          </div>
        </header>
        <nav className="flex gap-1 overflow-x-auto border-b border-slate-200 bg-white px-3 py-2 md:hidden dark:border-slate-800 dark:bg-slate-900" aria-label="Main (mobile)">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"}
              className={({ isActive }) => `whitespace-nowrap rounded px-2 py-1 text-xs ${isActive ? "bg-brand-50 text-brand-600" : "text-slate-600"}`}>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <main className="min-w-0 flex-1 px-4 py-6 sm:px-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
