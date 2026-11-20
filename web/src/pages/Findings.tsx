import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { PageHeader, SeverityBadge } from "../components/ui";
import { useProject } from "../project";

const ORDER = ["critical", "high", "medium", "low", "info"];

export function Findings() {
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["findings", projectId], queryFn: () => api.findings(projectId!), enabled: !!projectId });
  const rows = [...(q.data ?? [])].sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity) || a.kind.localeCompare(b.kind));
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader title="Findings" subtitle="Missing evidence, orphan tests, parse warnings and provenance problems from the latest ingestion." />
      <div className="card overflow-auto">
        <table className="table-base">
          <thead><tr><th>Severity</th><th>Kind</th><th>Message</th><th>Artifacts</th><th>Status</th></tr></thead>
          <tbody>
            {rows.map((f) => (
              <tr key={f.finding_id}>
                <td><SeverityBadge severity={f.severity} /></td>
                <td className="whitespace-nowrap font-mono text-xs">{f.kind}</td>
                <td className="text-sm">{f.message}</td>
                <td className="font-mono text-[11px]">{f.artifact_ids.join(", ")}</td>
                <td className="text-xs">{f.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="p-4 text-sm text-muted-foreground">No findings.</p>}
      </div>
    </QueryState>
  );
}

export function AuditLog() {
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["audit", projectId], queryFn: () => api.audit(projectId!), enabled: !!projectId });
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader title="Audit log" subtitle="Every human decision and every system change to requirement history, newest first." />
      <div className="card overflow-auto">
        <table className="table-base">
          <thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Target</th><th>Change</th><th>Comment</th></tr></thead>
          <tbody>
            {q.data?.map((a) => (
              <tr key={a.id}>
                <td className="whitespace-nowrap text-xs">{new Date(a.at).toLocaleString()}</td>
                <td className="text-sm">{a.actor}</td>
                <td className="font-mono text-xs">{a.action}</td>
                <td className="font-mono text-[11px]">{a.target_key}</td>
                <td className="font-mono text-[11px]">
                  {a.before?.status !== undefined ? `${String(a.before.status)} → ${String(a.after?.status)}` : ""}
                </td>
                <td className="text-xs">{a.comment}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {q.data?.length === 0 && <p className="p-4 text-sm text-muted-foreground">No actions recorded yet.</p>}
      </div>
    </QueryState>
  );
}
