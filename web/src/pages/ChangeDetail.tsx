import {
  ArrowRight,
  Check,
  CheckCircle,
  Code,
  DownloadSimple,
  FileText,
  Flask,
  GitBranch,
  ListChecks,
  Prohibit,
  Question,
  Robot,
  SealCheck,
  ArrowCounterClockwise,
  Warning,
  type Icon,
} from "@phosphor-icons/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, type ImpactDecision, type ImpactItem } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { HandoffPanel } from "../components/HandoffPanel";
import { PageHeader, Pill, SeverityBadge } from "../components/ui";
import { useActor, useProject } from "../project";

const LABEL_ICON: Record<string, Icon> = {
  Approval: SealCheck, HVETask: GitBranch, PlanStep: ListChecks, CodeArtifact: Code, TestCase: Flask,
  Source: FileText, ReviewFinding: Warning, Document: FileText,
};
const LABEL_NAME: Record<string, string> = {
  Approval: "Approval", HVETask: "HVE task", PlanStep: "Plan step", CodeArtifact: "Code", TestCase: "Test",
  Source: "Source document", ReviewFinding: "Review finding", Document: "Document", File: "File",
};
const CATEGORY_TEXT: Record<string, string> = {
  direct: "Explicitly linked to the requirement or its criteria by evidence-backed links.",
  indirect: "Connected through the implementing task's plan steps or the code the affected tests import.",
  possible: "Reached only through proposed links, flagged by deterministic rules (old limits, old file types), or found outside the graph by the impact-analyst agent with a verified citation.",
};

function ItemCard({ item, crId, actor }: { item: ImpactItem; crId: string; actor: string }) {
  const { projectId } = useProject();
  const qc = useQueryClient();
  const decide = useMutation({
    mutationFn: (decision: ImpactDecision["decision"]) => api.decideImpact(projectId!, crId, item.id, { decision, actor: actor.trim(), comment: null }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cr", projectId, crId] }),
  });
  const I = LABEL_ICON[item.label] ?? FileText;
  const disabled = actor.trim().length < 2 || decide.isPending;
  const statusPill = item.status === "confirmed"
    ? <span className="inline-flex items-center gap-1 rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-semibold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"><CheckCircle size={12} weight="fill" aria-hidden />confirmed by {item.decided_by}</span>
    : item.status === "not-affected"
      ? <span className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[11px] font-semibold text-muted-foreground"><Prohibit size={12} aria-hidden />not affected · {item.decided_by}</span>
      : <Pill tone="violet">proposed</Pill>;
  return (
    <li className={`card p-4 ${item.status === "not-affected" ? "border-dashed" : ""}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[11px] text-muted-foreground">#{item.rank}</span>
        <I size={18} aria-hidden className="text-secondary" />
        <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{LABEL_NAME[item.label] ?? item.label}</span>
        <span className="min-w-0 break-all font-mono text-sm font-semibold">{item.title}</span>
        <span className="text-xs tabular-nums text-muted-foreground">confidence {item.confidence.toFixed(2)}</span>
        {item.origin === "agent" && (
          <span className="inline-flex items-center gap-1 rounded bg-violet-50 px-1.5 py-0.5 text-[11px] font-semibold text-violet-800 dark:bg-violet-950 dark:text-violet-300">
            <Robot size={12} aria-hidden /> agent-proposed · citation verified
          </span>
        )}
        <span className="ml-auto">{statusPill}</span>
      </div>
      <ul className="mt-2 list-disc space-y-0.5 pl-5 text-sm">{item.evidence.map((e) => <li key={e}>{e}</li>)}</ul>
      {item.explanation && (
        <p className="mt-2 flex items-start gap-1.5 rounded-lg bg-violet-50 px-3 py-2 text-sm dark:bg-violet-950">
          <Robot size={16} aria-label="AI explanation" className="mt-0.5 shrink-0 text-violet-700 dark:text-violet-300" />
          <span><span className="font-semibold">AI explanation ({item.explanation_source}): </span>{item.explanation}</span>
        </p>
      )}
      <div className="mt-2 grid gap-1 text-sm sm:grid-cols-[auto_1fr]">
        <span className="text-muted-foreground">Action</span><span>{item.recommended_action}</span>
        <span className="text-muted-foreground">Reviewer</span><span>{item.reviewer}</span>
      </div>
      <details className="mt-1 text-xs text-muted-foreground">
        <summary>Trace path</summary>
        <ul className="mt-1 space-y-0.5 font-mono break-all">{item.paths.map((p) => <li key={p}>{p}</li>)}</ul>
      </details>
      <div className="mt-3 flex flex-wrap gap-2">
        {item.status !== "confirmed" && <button className="btn-ghost" disabled={disabled} onClick={() => decide.mutate("confirm")}><Check size={14} weight="bold" aria-hidden /> Affected</button>}
        {item.status !== "not-affected" && <button className="btn-ghost" disabled={disabled} onClick={() => decide.mutate("not-affected")}><Prohibit size={14} aria-hidden /> Not affected</button>}
        {item.status !== "proposed" && <button className="btn-ghost" disabled={disabled} onClick={() => decide.mutate("reset")}><ArrowCounterClockwise size={14} aria-hidden /> Reset</button>}
      </div>
      {decide.isError && <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">{String(decide.error)}</p>}
    </li>
  );
}

export default function ChangeDetail() {
  const { crId = "" } = useParams();
  const [params] = useSearchParams();
  const { projectId } = useProject();
  const [actor, setActor] = useActor();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["cr", projectId, crId], queryFn: () => api.changeRequest(projectId!, crId), enabled: !!projectId });
  const bulk = useMutation({
    mutationFn: async (ids: number[]) => {
      for (const id of ids) await api.decideImpact(projectId!, crId, id, { decision: "confirm", actor: actor.trim(), comment: "bulk: direct impact" });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cr", projectId, crId] }),
  });
  const d = q.data;
  const groups = (["direct", "indirect", "possible"] as const).map((k) => ({ k, items: (d?.items ?? []).filter((i) => i.category === k) }));
  const openDirect = (d?.items ?? []).filter((i) => i.category === "direct" && i.status === "proposed").map((i) => i.id);
  const pkg = d?.package as Record<string, any> | undefined;

  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      {d && pkg && (
        <>
          <nav className="mb-2 text-xs text-muted-foreground"><Link to="/changes" className="hover:underline">Change requests</Link> / {crId}</nav>
          {params.get("applied") && (
            <div role="status" className="mb-4 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
              <CheckCircle size={18} weight="fill" aria-hidden /> {crId} applied. {d.requirement_id} is now v{d.to_version}; review the impact below.
            </div>
          )}
          <PageHeader
            title={`${crId}: ${d.requirement_id} v${d.from_version} → v${d.to_version}`}
            subtitle={`${d.impact_summary} Applied by ${d.applied_by} · ${new Date(d.applied_at).toLocaleString()} · analysis provider ${d.provider}`}
            actions={
              <>
                <a className="btn-ghost" href={api.packageUrl(projectId!, crId, "md")} download><DownloadSimple size={16} aria-hidden /> Package (.md)</a>
                <a className="btn-ghost" href={api.packageUrl(projectId!, crId, "json")} download><DownloadSimple size={16} aria-hidden /> Package (.json)</a>
              </>
            }
          />

          <section aria-labelledby="diff" className="mb-6 grid grid-cols-1 gap-4 lg:grid-cols-2">
            <h2 id="diff" className="sr-only">Requirement change</h2>
            <div className="card p-4">
              <div className="flex items-center gap-2"><Pill>v{d.from_version} · superseded</Pill><span className="text-xs text-muted-foreground">kept for audit</span></div>
              <p className="mt-2 text-sm text-muted-foreground line-through decoration-muted-foreground/50">{d.diff.old_statement}</p>
              <p className="mt-2 font-mono text-[10px] text-muted-foreground">{d.diff.old_hash.slice(0, 23)}…</p>
            </div>
            <div className="card border-secondary/40 p-4">
              <div className="flex items-center gap-2"><Pill tone="brand">v{d.to_version} · current</Pill><span className="text-xs text-muted-foreground">from {d.document_path}</span></div>
              <p className="mt-2 text-sm font-medium">{d.diff.new_statement}</p>
              <p className="mt-2 font-mono text-[10px] text-muted-foreground">{d.diff.new_hash.slice(0, 23)}…</p>
            </div>
            <div className="card overflow-x-auto lg:col-span-2" tabIndex={0} role="region" aria-label="Constraint and criteria changes">
              <table className="table-base">
                <thead><tr><th>Constraint</th><th>v{d.from_version}</th><th /><th>v{d.to_version}</th></tr></thead>
                <tbody>
                  {d.diff.constraint_changes.map((c) => (
                    <tr key={c.kind}><td className="font-mono text-xs">{c.kind}</td><td>{c.old}</td><td><ArrowRight size={14} aria-label="changes to" /></td><td className="font-semibold">{c.new}</td></tr>
                  ))}
                  {(pkg.criteria as { id: string; text: string; change: string }[]).map((c) => (
                    <tr key={c.id}>
                      <td className="font-mono text-xs">{c.id}</td>
                      <td colSpan={2} className="text-xs text-muted-foreground">{c.change === "unchanged" ? "unchanged" : c.change}</td>
                      <td className={c.change === "unchanged" ? "text-muted-foreground" : ""}>{c.text}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <div className="mb-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
            <section className="card p-4" aria-labelledby="stale">
              <h2 id="stale" className="flex items-center gap-2 text-sm font-semibold"><SealCheck size={16} aria-hidden /> Approvals</h2>
              {d.stale_approvals.length === 0 ? <p className="mt-2 text-sm text-muted-foreground">No approvals of v{d.from_version}.</p> : (
                <ul className="mt-2 space-y-1.5 text-sm">
                  {d.stale_approvals.map((a) => (
                    <li key={a.id}>
                      <Pill>{a.state}</Pill> v{a.version} by {a.approver} ({a.role})
                    </li>
                  ))}
                </ul>
              )}
              <Link to={`/requirements/${d.requirement_id}`} className="mt-3 inline-flex items-center gap-1 text-sm text-secondary hover:underline">
                Review and approve v{d.to_version} <ArrowRight size={14} aria-hidden />
              </Link>
            </section>
            <section className="card p-4" aria-labelledby="contr">
              <h2 id="contr" className="flex items-center gap-2 text-sm font-semibold"><Warning size={16} aria-hidden /> Contradictions vs v{d.to_version} ({d.contradictions.length})</h2>
              <ul className="mt-2 space-y-1.5 text-sm">
                {d.contradictions.map((c) => <li key={c.finding_id} className="flex gap-1.5"><SeverityBadge severity={c.severity} /><span>{c.message}</span></li>)}
              </ul>
              {d.contradictions.length > 0 && <p className="mt-2 text-xs text-muted-foreground">Expected until HVE Core implements v{d.to_version}.</p>}
            </section>
            <section className="card p-4" aria-labelledby="oq">
              <h2 id="oq" className="flex items-center gap-2 text-sm font-semibold"><Question size={16} aria-hidden /> Open questions</h2>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{d.open_questions.map((x) => <li key={x}>{x}</li>)}</ul>
              {d.reason && <p className="mt-3 text-xs text-muted-foreground"><span className="font-semibold">Reason:</span> {d.reason}</p>}
            </section>
          </div>

          <section aria-labelledby="impact" className="mb-6">
            <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 id="impact" className="text-base font-semibold">Impact ({d.items.length} artifacts, {d.decided} reviewed)</h2>
                <p className="text-sm text-muted-foreground">Selected by graph evidence and deterministic rules, plus cited, verified finds of the impact-analyst agent outside the graph. Every item stays proposed until a person decides.</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-2 text-sm"><span className="text-muted-foreground">Reviewer</span>
                  <input className="field w-36" value={actor} onChange={(e) => setActor(e.target.value)} placeholder="your name" /></label>
                <button className="btn-secondary" disabled={actor.trim().length < 2 || openDirect.length === 0 || bulk.isPending}
                  onClick={() => bulk.mutate(openDirect)}>
                  <Check size={14} weight="bold" aria-hidden /> Confirm all direct ({openDirect.length})
                </button>
              </div>
            </div>
            {groups.map(({ k, items }) => items.length > 0 && (
              <div key={k} className="mb-5">
                <h3 className="text-sm font-semibold capitalize">{k} <span className="font-normal text-muted-foreground">({items.length})</span></h3>
                <p className="mb-2 text-xs text-muted-foreground">{CATEGORY_TEXT[k]}</p>
                <ul className="grid gap-3 xl:grid-cols-2">{items.map((i) => <ItemCard key={i.id} item={i} crId={crId} actor={actor} />)}</ul>
              </div>
            ))}
          </section>

          <HandoffPanel crId={crId} actor={actor} />

          <section aria-labelledby="pkg" className="card p-5">
            <h2 id="pkg" className="text-base font-semibold">HVE change package</h2>
            <p className="mt-1 text-sm text-muted-foreground">{pkg.hve_boundary as string}</p>
            <div className="mt-4 grid gap-5 lg:grid-cols-2">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Candidate components</h3>
                <div className="mt-1 flex flex-wrap gap-1.5">{(pkg.candidate_components as string[]).map((c) => <Pill key={c}>{c}</Pill>)}</div>
                <h3 className="mt-4 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Tests to review</h3>
                <ul className="mt-1 space-y-0.5 text-sm">{(pkg.tests_to_review as { test: string; impact: string }[]).map((t) => <li key={t.test}><span className="font-mono text-xs">{t.test}</span> <span className="text-xs text-muted-foreground">({t.impact})</span></li>)}</ul>
              </div>
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Required validations</h3>
                <ul className="mt-1 space-y-1 text-sm">{(pkg.required_validations as string[]).map((v) => <li key={v} className="flex gap-1.5"><span aria-hidden className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-sm border border-border" />{v}</li>)}</ul>
                <h3 className="mt-4 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Definition of done</h3>
                <ul className="mt-1 space-y-1 text-sm">{(pkg.definition_of_done as string[]).map((v) => <li key={v} className="flex gap-1.5"><span aria-hidden className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-sm border border-border" />{v}</li>)}</ul>
              </div>
            </div>
          </section>
        </>
      )}
    </QueryState>
  );
}
