import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { PageHeader, Pill, StatusBadge } from "../components/ui";
import { useProject } from "../project";

export default function Requirements() {
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["requirements", projectId], queryFn: () => api.requirements(projectId!), enabled: !!projectId });
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const rows = useMemo(
    () =>
      (q.data ?? []).filter(
        (r) =>
          (status === "all" || r.assurance_status === status) &&
          `${r.requirement_id} ${r.statement}`.toLowerCase().includes(search.toLowerCase()),
      ),
    [q.data, search, status],
  );

  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="Requirements"
        subtitle="Extracted from the BRD with their source passage. Everything starts as proposed-for-review until a human approves it."
        actions={
          <>
            <input
              type="search" placeholder="Search…" value={search} onChange={(e) => setSearch(e.target.value)}
              className="w-48 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
              aria-label="Search requirements"
            />
            <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status"
              className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900">
              <option value="all">All statuses</option>
              <option value="red">Red</option>
              <option value="amber">Amber</option>
              <option value="green">Green</option>
            </select>
          </>
        }
      />
      <div className="grid gap-3">
        {rows.map((r) => (
          <Link key={r.requirement_id} to={`/requirements/${r.requirement_id}`}
            className="card block p-4 transition hover:border-brand-500 hover:shadow-md">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-sm font-semibold">{r.requirement_id}</span>
              <span className="text-xs text-slate-500">v{r.version}{r.versions > 1 ? ` (${r.versions} versions)` : ""}</span>
              <StatusBadge status={r.assurance_status} />
              <Pill>{r.req_type}</Pill>
              <Pill tone={r.classification === "ai-proposed" ? "violet" : "slate"}>{r.classification}</Pill>
              <Pill tone="brand">{r.review_status}</Pill>
              <span className="ml-auto text-xs tabular-nums text-slate-500">
                {r.criteria_passing}/{r.criteria_total} criteria passing
              </span>
            </div>
            <p className="mt-2 text-sm">{r.statement}</p>
            <p className="mt-1 text-xs text-slate-500">{r.source ?? "No source passage (AI-proposed)"}</p>
          </Link>
        ))}
        {rows.length === 0 && <p className="text-sm text-slate-500">No requirements match.</p>}
      </div>
    </QueryState>
  );
}
