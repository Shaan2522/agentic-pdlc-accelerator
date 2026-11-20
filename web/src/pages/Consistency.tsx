import { ArrowsLeftRight, CheckCircle, Info, Scales, Warning } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type Finding } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { PageHeader, SeverityBadge } from "../components/ui";
import { useProject } from "../project";

function FindingCard({ f }: { f: Finding }) {
  const [rid, artifact] = f.artifact_ids;
  const evidence = (f.evidence ?? "").split(/ \| | \|\| /).filter(Boolean);
  return (
    <li className="card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <SeverityBadge severity={f.severity} />
        {rid && <Link to={`/requirements/${rid}`} className="font-mono text-xs font-semibold text-secondary hover:underline">{rid}</Link>}
        {artifact && <span className="inline-flex items-center gap-1 font-mono text-xs text-muted-foreground"><ArrowsLeftRight size={13} aria-label="conflicts with" />{artifact}</span>}
        <span className="ml-auto text-[11px] text-muted-foreground">deterministic check · {f.status}</span>
      </div>
      <p className="mt-2 text-sm">{f.message}</p>
      {evidence.length > 0 && (
        <ul className="mt-2 space-y-1 rounded-lg bg-muted px-3 py-2 font-mono text-[12px]">
          {evidence.map((e) => <li key={e} className="break-all">{e}</li>)}
        </ul>
      )}
    </li>
  );
}

export default function Consistency() {
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["consistency", projectId], queryFn: () => api.consistency(projectId!), enabled: !!projectId });
  const c = q.data;
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      {c && (
        <>
          <PageHeader
            title="Consistency"
            subtitle="Deterministic comparison of file-size limits and allowed file types across requirements, server configuration, the API contract and the frontend. These checks use exact values, not AI."
          />
          <div className="mb-5 flex items-start gap-2 rounded-lg border border-border bg-card px-4 py-3 text-sm text-muted-foreground">
            <Info size={18} aria-hidden className="mt-0.5 shrink-0 text-secondary" />
            <span><span className="font-semibold text-foreground">Unit convention:</span> {c.unit_convention}</span>
          </div>

          <section aria-labelledby="contr" className="mb-6">
            <h2 id="contr" className="mb-2 flex items-center gap-2 text-base font-semibold">
              <Warning size={18} weight="fill" aria-hidden className="text-red-600" />
              Contradictions ({c.contradictions.length})
            </h2>
            {c.contradictions.length === 0 ? (
              <p className="flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-400"><CheckCircle size={16} weight="fill" aria-hidden /> No contradictions found.</p>
            ) : (
              <ul className="grid gap-3 lg:grid-cols-2">{c.contradictions.map((f) => <FindingCard key={f.finding_id} f={f} />)}</ul>
            )}
          </section>

          <section aria-labelledby="amb">
            <h2 id="amb" className="mb-2 flex items-center gap-2 text-base font-semibold">
              <Scales size={18} aria-hidden className="text-amber-600" />
              Unit ambiguities ({c.unit_ambiguities.length})
            </h2>
            {c.unit_ambiguities.length === 0 ? (
              <p className="text-sm text-muted-foreground">None.</p>
            ) : (
              <ul className="grid gap-3 lg:grid-cols-2">{c.unit_ambiguities.map((f) => <FindingCard key={f.finding_id} f={f} />)}</ul>
            )}
          </section>
        </>
      )}
    </QueryState>
  );
}
