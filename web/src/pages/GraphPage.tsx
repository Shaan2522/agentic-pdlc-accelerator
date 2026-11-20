import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import TraceGraph, { GraphLegend } from "../components/TraceGraph";
import { PageHeader } from "../components/ui";
import { useProject } from "../project";

export default function GraphPage() {
  const { projectId } = useProject();
  const reqs = useQuery({ queryKey: ["requirements", projectId], queryFn: () => api.requirements(projectId!), enabled: !!projectId });
  const [focus, setFocus] = useState("REQ-014");
  const [hops, setHops] = useState(2);
  const g = useQuery({
    queryKey: ["graph", projectId, focus, hops],
    queryFn: () => api.graph(projectId!, focus || undefined, hops),
    enabled: !!projectId && !!reqs.data,
  });

  return (
    <QueryState isLoading={reqs.isLoading} error={reqs.error}>
      <PageHeader
        title="Assurance graph"
        subtitle="Requirements, criteria, tests, results, HVE tasks, plan steps, code and review findings. Click a requirement node to open it."
        actions={
          <>
            <select value={focus} onChange={(e) => setFocus(e.target.value)} aria-label="Focus requirement"
              className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900">
              <option value="">Whole project</option>
              {reqs.data?.map((r) => <option key={r.requirement_id} value={r.requirement_id}>{r.requirement_id}</option>)}
            </select>
            <select value={hops} onChange={(e) => setHops(Number(e.target.value))} aria-label="Hops" disabled={!focus}
              className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900">
              <option value={1}>1 hop</option><option value={2}>2 hops</option><option value={3}>3 hops</option>
            </select>
          </>
        }
      />
      <div className="mb-2 flex flex-wrap justify-between gap-2 text-xs text-slate-500">
        <span>{g.data ? `${g.data.nodes.length} nodes · ${g.data.edges.length} edges` : ""}</span>
        <GraphLegend />
      </div>
      {g.isError && <p className="text-sm text-red-700">{String(g.error)}</p>}
      {g.data && <TraceGraph graph={g.data} height={680} />}
    </QueryState>
  );
}
