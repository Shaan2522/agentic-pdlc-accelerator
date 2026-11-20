import { ArrowRight, CheckCircle, FileText, GitPullRequest, Warning } from "@phosphor-icons/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type AvailableChangeRequest } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { PageHeader, Pill } from "../components/ui";
import { useActor, useProject } from "../project";

function ApplyCard({ cr }: { cr: AvailableChangeRequest }) {
  const { projectId } = useProject();
  const [actor] = useActor();
  const [confirming, setConfirming] = useState(false);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const apply = useMutation({
    mutationFn: () => api.applyChangeRequest(projectId!, cr.path, actor.trim()),
    onSuccess: (d) => { qc.invalidateQueries(); navigate(`/changes/${d.cr_id}?applied=1`); },
  });
  const canApply = actor.trim().length >= 2 && !cr.applied && cr.warnings.length === 0;
  return (
    <li className="card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <GitPullRequest size={18} aria-hidden className="text-secondary" />
        <span className="font-mono text-sm font-semibold">{cr.cr_id ?? "unknown"}</span>
        <span className="text-xs text-muted-foreground">targets</span>
        <span className="font-mono text-xs font-semibold">{cr.requirement_id ?? "?"}</span>
        <span className="text-xs text-muted-foreground">· {cr.path}</span>
        {cr.applied ? <Pill tone="brand">applied</Pill> : <Pill>not applied</Pill>}
      </div>
      <p className="mt-2 text-sm"><span className="text-muted-foreground">New statement: </span>{cr.new_statement}</p>
      {cr.warnings.length > 0 && (
        <ul className="mt-2 text-sm text-red-700 dark:text-red-400">{cr.warnings.map((w) => <li key={w} className="flex items-center gap-1"><Warning size={14} aria-hidden />{w}</li>)}</ul>
      )}
      {!cr.applied && (
        <div className="mt-3">
          {!confirming ? (
            <button className="btn-secondary" disabled={!canApply} onClick={() => setConfirming(true)}>Apply change request…</button>
          ) : (
            <div role="alertdialog" aria-labelledby={`cf-${cr.cr_id}`} className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm dark:border-amber-800 dark:bg-amber-950">
              <p id={`cf-${cr.cr_id}`} className="font-semibold">Apply {cr.cr_id} to {cr.requirement_id}?</p>
              <p className="mt-1 text-muted-foreground">
                This creates a new requirement version (the current one is kept as superseded), marks affected evidence
                and approvals as stale, and generates the HVE change package. It cannot be undone.
              </p>
              <div className="mt-3 flex gap-2">
                <button className="btn-primary" disabled={apply.isPending} onClick={() => apply.mutate()}>
                  {apply.isPending ? "Analysing impact…" : "Yes, apply"}
                </button>
                <button className="btn-ghost" onClick={() => setConfirming(false)} disabled={apply.isPending}>Cancel</button>
              </div>
              {apply.isError && <p role="alert" className="mt-2 text-red-700 dark:text-red-400">{String(apply.error)}</p>}
            </div>
          )}
          {actor.trim().length < 2 && <p className="mt-2 text-xs text-muted-foreground">Set your reviewer name (top of this page) to apply.</p>}
        </div>
      )}
    </li>
  );
}

export default function Changes() {
  const { projectId } = useProject();
  const [actor, setActor] = useActor();
  const available = useQuery({ queryKey: ["cr-available", projectId], queryFn: () => api.availableChangeRequests(projectId!), enabled: !!projectId });
  const applied = useQuery({ queryKey: ["crs", projectId], queryFn: () => api.changeRequests(projectId!), enabled: !!projectId });
  return (
    <QueryState isLoading={available.isLoading || applied.isLoading} error={available.error ?? applied.error}>
      <PageHeader
        title="Change requests"
        subtitle="Apply a requirement change to see what it affects, which evidence and approvals become stale, and the change package to hand to HVE Core."
        actions={
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">Reviewer</span>
            <input className="field w-40" value={actor} onChange={(e) => setActor(e.target.value)} placeholder="your name" />
          </label>
        }
      />
      <section aria-labelledby="applied" className="mb-6">
        <h2 id="applied" className="mb-2 text-base font-semibold">Applied</h2>
        {applied.data?.length === 0 && <p className="text-sm text-muted-foreground">No change requests applied yet.</p>}
        <ul className="grid gap-3">
          {applied.data?.map((c) => (
            <li key={c.id}>
              <Link to={`/changes/${c.cr_id}`} className="card-link flex flex-wrap items-center gap-3 p-4">
                <span className="font-mono text-sm font-semibold">{c.cr_id}</span>
                <span className="text-sm">{c.requirement_id} v{c.from_version} <ArrowRight size={12} aria-hidden className="inline" /> v{c.to_version}</span>
                <span className="flex gap-1.5 text-xs">
                  {(["direct", "indirect", "possible"] as const).map((k) => <Pill key={k}>{c.counts[k] ?? 0} {k}</Pill>)}
                </span>
                <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                  <CheckCircle size={14} aria-hidden /> {c.decided}/{Object.values(c.counts).reduce((a, b) => a + b, 0)} reviewed
                </span>
                <span className="ml-auto text-xs text-muted-foreground">by {c.applied_by} · {new Date(c.applied_at).toLocaleString()}</span>
              </Link>
            </li>
          ))}
        </ul>
      </section>
      <section aria-labelledby="avail">
        <h2 id="avail" className="mb-2 flex items-center gap-2 text-base font-semibold"><FileText size={18} aria-hidden /> Change-request documents</h2>
        <ul className="grid gap-3">{available.data?.map((c) => <ApplyCard key={c.path} cr={c} />)}</ul>
        {available.data?.length === 0 && <p className="text-sm text-muted-foreground">No documents in the dataset's change_requests/ folder.</p>}
      </section>
    </QueryState>
  );
}
