import { ArrowCounterClockwise, CheckCircle, Prohibit } from "@phosphor-icons/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type FindingDecision } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { PageHeader, Pill, SeverityBadge } from "../components/ui";
import { useActor, useProject } from "../project";

const ORDER = ["critical", "high", "medium", "low", "info"];

export function Findings() {
  const { projectId } = useProject();
  const [actor, setActor] = useActor();
  const [show, setShow] = useState<"open" | "all">("open");
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["findings", projectId], queryFn: () => api.findings(projectId!), enabled: !!projectId });
  const decide = useMutation({
    mutationFn: ({ id, status }: { id: number; status: FindingDecision["status"] }) =>
      api.decideFinding(projectId!, id, { status, actor: actor.trim(), comment: null }),
    onSuccess: () => qc.invalidateQueries(),
  });
  const all = [...(q.data ?? [])].sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity) || a.kind.localeCompare(b.kind));
  const rows = show === "open" ? all.filter((f) => f.status === "requires-review") : all;
  const disabled = actor.trim().length < 2 || decide.isPending;
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="Findings"
        subtitle="Contradictions, missing evidence, orphan tests, provenance and parse warnings. Resolving or dismissing a finding is a recorded human decision; an unresolved contradiction keeps the requirement red."
        actions={
          <>
            <label className="flex items-center gap-2 text-sm"><span className="text-muted-foreground">Reviewer</span>
              <input className="field w-36" value={actor} onChange={(e) => setActor(e.target.value)} placeholder="your name" /></label>
            <select className="field" value={show} onChange={(e) => setShow(e.target.value as "open" | "all")} aria-label="Show findings">
              <option value="open">Open ({all.filter((f) => f.status === "requires-review").length})</option>
              <option value="all">All ({all.length})</option>
            </select>
          </>
        }
      />
      {decide.isError && <p role="alert" className="mb-3 text-sm text-red-700 dark:text-red-400">{String(decide.error)}</p>}
      <div className="card overflow-auto" tabIndex={0} role="region" aria-label="Scrollable table">
        <table className="table-base">
          <thead><tr><th>Severity</th><th>Kind</th><th>Message</th><th>Artifacts</th><th>Status</th><th>Decision</th></tr></thead>
          <tbody>
            {rows.map((f) => (
              <tr key={f.finding_id}>
                <td><SeverityBadge severity={f.severity} /></td>
                <td className="whitespace-nowrap font-mono text-xs">{f.kind}</td>
                <td className="min-w-64 text-sm">{f.message}</td>
                <td className="font-mono text-[11px]">{f.artifact_ids.join(", ")}</td>
                <td><Pill tone={f.status === "requires-review" ? "violet" : "slate"}>{f.status}</Pill></td>
                <td className="whitespace-nowrap">
                  {f.id != null && (f.status === "requires-review" ? (
                    <div className="flex gap-1.5">
                      <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => decide.mutate({ id: f.id!, status: "resolved" })}>
                        <CheckCircle size={14} aria-hidden /> Resolved</button>
                      <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => decide.mutate({ id: f.id!, status: "dismissed" })}>
                        <Prohibit size={14} aria-hidden /> Dismiss</button>
                    </div>
                  ) : (
                    <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => decide.mutate({ id: f.id!, status: "requires-review" })}>
                      <ArrowCounterClockwise size={14} aria-hidden /> Reopen</button>
                  ))}
                </td>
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
      <div className="card overflow-auto" tabIndex={0} role="region" aria-label="Scrollable table">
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
