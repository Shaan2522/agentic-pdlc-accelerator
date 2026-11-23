import { ArrowCounterClockwise, Check, LockSimple, X } from "@phosphor-icons/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type Link as TraceLink, type LinkDecision } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { LinkBadge, PageHeader } from "../components/ui";
import { Verdict } from "./Investigation";
import { useActor, useProject } from "../project";

export default function Links() {
  const { projectId } = useProject();
  const [actor, setActor] = useActor();
  const [view, setView] = useState<"review" | "all">("review");
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["links", projectId, view],
    queryFn: () => api.links(projectId!, view === "review" ? { reviewable: true } : {}),
    enabled: !!projectId,
  });
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: number; decision: LinkDecision["decision"] }) =>
      api.decideLink(projectId!, id, { decision, actor: actor.trim(), comment: null }),
    onSuccess: () => qc.invalidateQueries(),
  });
  const canDecide = actor.trim().length >= 2;

  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="Link review"
        subtitle="Rule-based and AI links start as proposed. A human confirms or rejects them; verified links are backed by exact IDs, git or test results and cannot be overridden here."
        actions={
          <>
            <label className="flex items-center gap-2 text-sm">
              <span className="text-muted-foreground">Reviewer</span>
              <input value={actor} onChange={(e) => setActor(e.target.value)} placeholder="your name"
                className="w-36 field" />
            </label>
            <div className="inline-flex rounded-lg border border-border p-0.5" role="tablist">
              {(["review", "all"] as const).map((v) => (
                <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)}
                  className={`rounded-md px-3 py-1 text-sm ${view === v ? "bg-primary text-on-primary" : "text-muted-foreground"}`}>
                  {v === "review" ? "Needs review" : "All links"}
                </button>
              ))}
            </div>
          </>
        }
      />
      {!canDecide && (
        <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          Enter your name as reviewer to confirm or reject links. Every decision is written to the audit log.
        </p>
      )}
      {decide.isError && <p role="alert" className="mb-3 text-sm text-red-700 dark:text-red-400">{String(decide.error)}</p>}
      <div className="card overflow-auto" tabIndex={0} role="region" aria-label="Scrollable table">
        <table className="table-base">
          <thead><tr><th>From</th><th>Relation</th><th>To</th><th>Status</th><th>Evidence</th><th>Decision</th></tr></thead>
          <tbody>
            {q.data?.map((l) => (
              <Row key={l.id} l={l} disabled={!canDecide || decide.isPending}
                onDecide={(decision) => decide.mutate({ id: l.id, decision })} />
            ))}
          </tbody>
        </table>
        {q.data?.length === 0 && <p className="p-4 text-sm text-muted-foreground">Nothing to review.</p>}
      </div>
    </QueryState>
  );
}

function Row({ l, disabled, onDecide }: { l: TraceLink; disabled: boolean; onDecide: (d: LinkDecision["decision"]) => void }) {
  const reviewable = l.status !== "verified";
  return (
    <tr>
      <td className="min-w-40"><div className="text-[10px] uppercase text-muted-foreground">{l.src_label}</div><div className="font-mono text-xs">{l.src_title}</div></td>
      <td className="font-mono text-[11px]">{l.rel_type}</td>
      <td className="min-w-40"><div className="text-[10px] uppercase text-muted-foreground">{l.dst_label}</div><div className="font-mono text-xs">{l.dst_title}</div></td>
      <td className="whitespace-nowrap">
        <LinkBadge status={l.status} source={l.link_source} />
        <div className="mt-1 text-[11px] text-muted-foreground">conf {l.confidence.toFixed(2)}</div>
        {l.decided_by && <div className="text-[11px] text-muted-foreground">by {l.decided_by}</div>}
      </td>
      <td className="max-w-sm text-xs text-muted-foreground">
        {l.evidence}
        {l.agent_assessment && (
          <div className="mt-1.5 border-t border-border pt-1.5">
            <div className="text-[10px] uppercase">Trace investigator</div>
            <Verdict verdict={l.agent_assessment.verdict} />
            <span className="ml-1 text-[11px]">{l.agent_assessment.verified ? "(evidence verified)" : "(evidence not verified)"}</span>
            <p className="mt-0.5 text-foreground">{l.agent_assessment.rationale}</p>
            <Link to="/investigation" className="inline-block py-1 text-primary underline">Cited evidence</Link>
          </div>
        )}
      </td>
      <td className="whitespace-nowrap">
        {reviewable ? (<>
          <div className="flex gap-1.5">
            {l.status !== "confirmed" && !l.stale_reason && <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => onDecide("confirm")}><Check size={14} weight="bold" aria-hidden /> Confirm</button>}
            {l.status !== "rejected" && <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => onDecide("reject")}><X size={14} weight="bold" aria-hidden /> Reject</button>}
            {l.human_decision && <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => onDecide("reset")}><ArrowCounterClockwise size={14} aria-hidden /> Reset</button>}
          </div>
          {l.status === "stale" && <p className="mt-1 max-w-48 whitespace-normal text-[11px] text-muted-foreground">Clears when its evidence changes. Reject it if it no longer applies.</p>}
        </>) : (
          <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground"><LockSimple size={12} aria-hidden /> evidence-backed</span>
        )}
      </td>
    </tr>
  );
}
