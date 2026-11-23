import { CheckCircle, Circle, CircleHalf, WarningCircle } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, type CriterionDetail, type TaskDetail } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import ApprovalPanel from "../components/ApprovalPanel";
import RequirementEditor from "../components/RequirementEditor";
import TraceGraph, { GraphLegend } from "../components/TraceGraph";
import { LinkBadge, Outcome, PageHeader, Pill, SeverityBadge, StatusBadge } from "../components/ui";
import { useProject } from "../project";

export default function RequirementDetail() {
  const { rid = "" } = useParams();
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["requirement", projectId, rid], queryFn: () => api.requirement(projectId!, rid), enabled: !!projectId });
  const g = useQuery({ queryKey: ["graph", projectId, rid], queryFn: () => api.graph(projectId!, rid), enabled: !!projectId && !!q.data });
  const d = q.data;

  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      {d && (
        <>
          <nav className="mb-2 text-xs text-muted-foreground"><Link to="/requirements" className="hover:underline">Requirements</Link> / {rid}</nav>
          <PageHeader
            title={`${d.requirement.requirement_id} · v${d.requirement.version}`}
            subtitle={
              <span className="flex flex-wrap items-center gap-2">
                <StatusBadge status={d.requirement.assurance_status} />
                <Pill>{d.requirement.req_type}</Pill>
                <Pill tone={d.requirement.classification === "ai-proposed" ? "violet" : "slate"}>{d.requirement.classification}</Pill>
                <Pill tone="brand">{d.requirement.review_status}</Pill>
                <span>confidence {d.requirement.confidence.toFixed(2)}</span>
              </span>
            }
          />

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-5">
            <div className="min-w-0 space-y-4 xl:col-span-3">
              <section className="card p-5">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold">Requirement</h2>
                  <RequirementEditor key={d.requirement.version} requirementId={d.requirement.requirement_id}
                    version={d.requirement.version} statement={d.requirement.statement} criteria={d.criteria} />
                </div>
                <p className="mt-2 text-base">{d.requirement.statement}</p>
                {d.reasons.length > 0 && (
                  <ul className="mt-4 space-y-1 text-sm">
                    {d.reasons.map((r) => (
                      <li key={r} className={r.startsWith("RED") ? "text-red-700 dark:text-red-400" : "text-amber-800 dark:text-amber-300"}>
                        {r.startsWith("RED") ? <WarningCircle size={15} weight="fill" aria-label="Red" className="mr-1 inline align-[-2px]" /> : <CircleHalf size={15} weight="fill" aria-label="Amber" className="mr-1 inline align-[-2px]" />}{r.replace(/^(RED|AMBER): /, "")}
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="card p-5" aria-labelledby="src">
                <h2 id="src" className="text-sm font-semibold">Source passage</h2>
                {d.source ? (
                  <>
                    <p className="mt-1 text-xs text-muted-foreground">{d.source.document} · §{d.source.section} · lines {d.source.line_start}–{d.source.line_end}</p>
                    <pre tabIndex={0} aria-label="Source passage" className="mt-3 overflow-x-auto rounded-lg bg-muted py-2 font-mono text-xs leading-relaxed">
                      {d.source.lines.map((l) => (
                        <div key={l.number} className={l.highlighted ? "bg-yellow-100 dark:bg-yellow-900/40" : ""}>
                          <span className="inline-block w-10 select-none pr-3 text-right text-muted-foreground">{l.number}</span>
                          {l.text || " "}
                        </div>
                      ))}
                    </pre>
                  </>
                ) : (
                  <p className="mt-2 text-sm text-violet-700 dark:text-violet-300">No supporting passage: this item is AI-proposed and needs human review.</p>
                )}
              </section>

              <section className="card overflow-hidden" aria-labelledby="ac">
                <h2 id="ac" className="px-5 pt-4 text-sm font-semibold">Acceptance criteria and test evidence</h2>
                <ul className="divide-y divide-border">
                  {d.criteria.map((c) => <Criterion key={c.criterion_id} c={c} />)}
                </ul>
              </section>
            </div>

            <div className="min-w-0 space-y-4 xl:col-span-2">
              <ApprovalPanel requirementId={d.requirement.requirement_id} version={d.requirement.version}
                reviewStatus={d.requirement.review_status} approvals={d.approvals} />
              <section className="card p-5" aria-labelledby="impl">
                <h2 id="impl" className="text-sm font-semibold">Implementation (HVE Core)</h2>
                {d.tasks.length === 0 && <p className="mt-2 text-sm text-amber-800 dark:text-amber-300">No HVE task addresses this requirement.</p>}
                {d.tasks.map((t) => <Task key={t.key} t={t} />)}
              </section>

              <section className="card p-5" aria-labelledby="rev">
                <h2 id="rev" className="text-sm font-semibold">Review findings</h2>
                {d.review_findings.length === 0 && <p className="mt-2 text-sm text-muted-foreground">None.</p>}
                <ul className="mt-2 space-y-2">
                  {d.review_findings.map((f) => (
                    <li key={f.key} className="text-sm">
                      <SeverityBadge severity={f.severity} /> <span className="font-mono text-xs">{f.task_id} {f.finding_id}</span>
                      <div className="mt-0.5">{f.title}</div>
                      <div className="text-xs text-muted-foreground">{f.resolved ? "resolved" : "unresolved"}</div>
                    </li>
                  ))}
                </ul>
              </section>

              <section className="card p-5" aria-labelledby="ver">
                <h2 id="ver" className="text-sm font-semibold">Version history</h2>
                <ol className="mt-2 space-y-2">
                  {d.versions.map((v) => (
                    <li key={v.version} className="text-sm">
                      <span className="font-semibold">v{v.version}</span>{" "}
                      <Pill tone={v.is_current ? "brand" : "slate"}>{v.review_status}</Pill>
                      <span className="ml-2 text-xs text-muted-foreground">{new Date(v.created_at).toLocaleString()}</span>
                      <div className={v.is_current ? "" : "text-muted-foreground line-through decoration-slate-300"}>{v.statement}</div>
                      <div className="font-mono text-[10px] text-muted-foreground">{v.content_hash.slice(0, 23)}… · {v.change_request_id ? `from ${v.change_request_id}` : v.source_document}</div>
                    </li>
                  ))}
                </ol>
              </section>

              {d.findings.length > 0 && (
                <section className="card p-5" aria-labelledby="fnd">
                  <h2 id="fnd" className="text-sm font-semibold">Findings</h2>
                  <ul className="mt-2 space-y-1.5 text-sm">
                    {d.findings.map((f) => <li key={f.finding_id}><SeverityBadge severity={f.severity} /> {f.message}</li>)}
                  </ul>
                </section>
              )}
            </div>
          </div>

          <section className="mt-6" aria-labelledby="gr">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <h2 id="gr" className="text-sm font-semibold">Trace graph (2 hops)</h2>
              <GraphLegend />
            </div>
            {g.data && <TraceGraph graph={g.data} height={520} />}
          </section>
        </>
      )}
    </QueryState>
  );
}

function Criterion({ c }: { c: CriterionDetail }) {
  return (
    <li className="px-5 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs font-semibold">{c.criterion_id}</span>
        <StatusBadge status={c.status} />
        <Pill>{c.kind}</Pill>
        {c.origin === "generated" && <Pill tone="violet">AI-generated · {c.review_status}</Pill>}
        {c.line_start && <span className="text-[11px] text-muted-foreground">{c.document ? `${c.document} · ` : "source "}line {c.line_start}</span>}
      </div>
      <p className="mt-1 text-sm">{c.text}</p>
      {c.tests.length === 0 ? (
        <p className="mt-1.5 text-sm inline-flex items-center gap-1 font-semibold text-red-700 dark:text-red-400"><WarningCircle size={15} weight="fill" aria-hidden /> No test linked</p>
      ) : (
        <ul className="mt-1.5 space-y-1">
          {c.tests.map((t) => (
            <li key={t.key} className="flex flex-wrap items-center gap-2 text-sm">
              <Outcome outcome={t.outcome} />
              <span className="font-mono text-xs">{t.name}</span>
              <LinkBadge status={t.link.status} source={t.link.link_source} />
              {t.link.confidence != null && t.link.status !== "verified" && (
                <span className="text-[11px] text-muted-foreground">conf {t.link.confidence.toFixed(2)}</span>
              )}
              {t.link.evidence && <span className="w-full pl-5 text-[11px] text-muted-foreground">{t.link.evidence}</span>}
              {t.message && <span className="w-full pl-5 text-[11px] text-red-700 dark:text-red-400">{t.message}</span>}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Task({ t }: { t: TaskDetail }) {
  return (
    <div className="mt-3 rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs font-semibold">{t.task_id}</span>
        <LinkBadge status={t.link.status} source={t.link.link_source} />
        {t.review_outcome && (
          <Pill tone={t.review_outcome === "Conformant" ? "brand" : "violet"}>review: {t.review_outcome}</Pill>
        )}
      </div>
      <div className="mt-1 text-sm">{t.title}</div>
      {t.link.evidence && <div className="mt-0.5 text-[11px] text-muted-foreground">{t.link.evidence}</div>}
      {t.steps.map((s) => (
        <div key={s.key} className="mt-2 border-l-2 border-amber-300 pl-3">
          <div className="text-xs"><span className="font-mono font-semibold">{s.step_id}</span> {s.completed ? <CheckCircle size={13} weight="fill" aria-label="completed" className="inline align-[-2px] text-emerald-600" /> : <Circle size={13} aria-label="open" className="inline align-[-2px]" />} {s.title}</div>
          <ul className="mt-1 space-y-0.5">
            {s.files.map((f) => (
              <li key={f.path} className="flex items-center gap-2 text-xs">
                <span className="font-mono">{f.path}</span>
                <LinkBadge status={f.link.status} />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
