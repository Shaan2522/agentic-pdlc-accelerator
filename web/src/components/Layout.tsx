import {
  ArrowsClockwise,
  ArrowsLeftRight,
  ClockCounterClockwise,
  Robot,
  ChartBar,
  Detective,
  FlowArrow,
  GitPullRequest,
  Gauge,
  Graph,
  ListChecks,
  Scales,
  ShieldCheck,
  Table,
  Target,
  WarningCircle,
  type Icon,
} from "@phosphor-icons/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { api } from "../api/client";
import { useProject } from "../project";

const NAV: { group: string; items: { to: string; label: string; icon: Icon }[] }[] = [
  { group: "Overview", items: [{ to: "/", label: "Dashboard", icon: Gauge }] },
  {
    group: "Traceability",
    items: [
      { to: "/requirements", label: "Requirements", icon: ListChecks },
      { to: "/rtm", label: "Traceability matrix", icon: Table },
      { to: "/graph", label: "Trace graph", icon: Graph },
      { to: "/links", label: "Link review", icon: ArrowsLeftRight },
    ],
  },
  {
    group: "Change",
    items: [
      { to: "/changes", label: "Change impact", icon: GitPullRequest },
      { to: "/handoffs", label: "HVE handoffs", icon: FlowArrow },
    ],
  },
  {
    group: "AI agents",
    items: [
      { to: "/agents", label: "Agent runs", icon: Robot },
      { to: "/investigation", label: "Trace investigation", icon: Detective },
    ],
  },
  {
    group: "Assurance",
    items: [
      { to: "/coverage", label: "Test coverage", icon: Target },
      { to: "/consistency", label: "Consistency", icon: Scales },
      { to: "/quality", label: "Requirement quality", icon: ShieldCheck },
      { to: "/findings", label: "Findings", icon: WarningCircle },
      { to: "/audit", label: "Audit log", icon: ClockCounterClockwise },
    ],
  },
  {
    group: "Evaluation",
    items: [{ to: "/evaluation", label: "Evaluation", icon: ChartBar }],
  },
];
const FLAT = NAV.flatMap((g) => g.items);

function HealthBadge() {
  const { data, isError } = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30_000 });
  if (isError) return <span className="rounded bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-800 dark:bg-red-950 dark:text-red-300">API offline</span>;
  if (!data) return null;
  const fallback = data.database_fallback;
  return (
    <span
      title={fallback ? "Running on the local SQLite fallback. PostgreSQL is the target system of record." : "Connected to PostgreSQL"}
      className={`whitespace-nowrap rounded px-2 py-0.5 text-xs font-semibold ${
        !data.database_ok ? "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300"
          : fallback ? "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-300"
            : "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
      }`}
    >
      DB: {data.database_backend}{fallback ? " (fallback)" : ""}
    </span>
  );
}

function GraphBadge() {
  const { data } = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30_000 });
  if (!data) return null;
  const ok = data.graph_ok;
  return (
    <span title={data.graph_error ?? (data.graph_backend === "neo4j" ? "Projection synced to Neo4j after every write" : "In-memory graph projection")}
      className={`hidden whitespace-nowrap rounded px-2 py-0.5 text-xs font-semibold sm:inline ${ok ? "bg-muted text-muted-foreground" : "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300"}`}>
      Graph: {data.graph_backend}{ok ? "" : " (unavailable)"}
    </span>
  );
}

export function IngestButton({ primary = false }: { primary?: boolean }) {
  const { projectId } = useProject();
  const qc = useQueryClient();
  const health = useQuery({ queryKey: ["health"], queryFn: api.health });
  const providers = health.data?.available_providers ?? ["offline"];
  const [provider, setProvider] = useState<string>("");
  const chosen = provider || health.data?.llm_provider || "offline";
  const m = useMutation({
    mutationFn: () => api.ingest(projectId!, providers.includes(chosen) ? chosen : "offline"),
    onSuccess: () => qc.invalidateQueries(),
  });
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <label className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
        <span className="sr-only sm:not-sr-only">AI provider</span>
        <select className="field !min-h-8 !py-1 !text-sm" value={providers.includes(chosen) ? chosen : "offline"}
          onChange={(e) => setProvider(e.target.value)} aria-label="AI provider for ingestion">
          {providers.map((p) => <option key={p} value={p}>{p === "offline" ? "Offline rules" : p === "groq" ? "Groq" : "Azure OpenAI"}</option>)}
        </select>
      </label>
      <button className={primary ? "btn-primary" : "btn-ghost"} disabled={!projectId || m.isPending} onClick={() => m.mutate()}>
        <ArrowsClockwise size={16} aria-hidden className={m.isPending ? "animate-spin" : ""} />
        {m.isPending ? "Ingesting…" : "Run ingestion"}
      </button>
      {m.isError && <span role="alert" className="text-xs text-red-700 dark:text-red-400">{String(m.error)}</span>}
    </span>
  );
}

export default function Layout() {
  const { projectId, projects, setProjectId } = useProject();
  const project = projects.find((p) => p.id === projectId);
  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-border bg-card md:flex">
        <div className="flex items-center gap-2.5 px-5 py-4">
          <img src="/favicon.svg" alt="" className="h-8 w-8" />
          <div>
            <div className="font-heading text-sm font-semibold leading-tight text-primary">HVE Assurance</div>
            <div className="text-[11px] text-muted-foreground">Traceability &amp; change impact</div>
          </div>
        </div>
        <nav className="flex flex-col gap-4 px-3 py-2" aria-label="Main">
          {NAV.map((g) => (
            <div key={g.group}>
              <div className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{g.group}</div>
              {g.items.map(({ to, label, icon: I }) => (
                <NavLink key={to} to={to} end={to === "/"}
                  className={({ isActive }) =>
                    `flex min-h-9 items-center gap-2.5 rounded-lg px-3 py-1.5 text-sm transition-colors duration-150 ${
                      isActive ? "bg-primary/10 font-semibold text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground"
                    }`}>
                  {({ isActive }) => (<><I size={18} weight={isActive ? "fill" : "regular"} aria-hidden />{label}</>)}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="mt-auto border-t border-border px-5 py-4 text-[11px] leading-relaxed text-muted-foreground">
          AI proposes · deterministic evidence verifies · humans approve
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center gap-3 border-b border-border bg-card px-4 py-2.5 sm:px-6">
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">Project</span>
            <select className="field !min-h-8 !py-1 !text-sm" value={projectId ?? ""} onChange={(e) => setProjectId(e.target.value)}>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.id}</option>)}
            </select>
          </label>
          {project && <span className="hidden text-sm text-muted-foreground lg:inline">{project.name}</span>}
          <div className="ml-auto flex flex-wrap items-center gap-3">
            <HealthBadge />
            <GraphBadge />
            <IngestButton />
          </div>
        </header>
        <nav className="flex gap-1 overflow-x-auto border-b border-border bg-card px-3 py-2 md:hidden" aria-label="Main (mobile)">
          {FLAT.map(({ to, label }) => (
            <NavLink key={to} to={to} end={to === "/"}
              className={({ isActive }) => `whitespace-nowrap rounded px-2.5 py-1.5 text-xs ${isActive ? "bg-primary/10 font-semibold text-primary" : "text-muted-foreground"}`}>
              {label}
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
