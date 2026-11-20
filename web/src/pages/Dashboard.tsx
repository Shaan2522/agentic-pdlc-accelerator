import { ArrowRight, CheckSquare, Code, GitPullRequest, ListChecks, Scales, SealCheck, ShieldCheck, UserCheck } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { Bar, PageHeader, SeverityBadge, Stat, StatusBadge } from "../components/ui";
import { useProject } from "../project";

export default function Dashboard() {
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["dashboard", projectId], queryFn: () => api.dashboard(projectId!), enabled: !!projectId });
  const reqs = useQuery({ queryKey: ["requirements", projectId], queryFn: () => api.requirements(projectId!), enabled: !!projectId && !!q.data });
  const d = q.data;

  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      {d && (
        <>
          <PageHeader
            title="Assurance dashboard"
            subtitle={
              d.last_run
                ? `Last ingestion #${d.last_run.id} · ${new Date(d.last_run.finished_at ?? d.last_run.started_at).toLocaleString()} · provider ${d.last_run.provider} · repo ${String(d.last_run.summary.repo ?? "–")}`
                : "Not ingested yet"
            }
          />

          <section aria-labelledby="sum" className="mb-6">
            <h2 id="sum" className="sr-only">Summary</h2>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat icon={ListChecks} label="Requirements" value={d.requirements_total}
                hint={`${d.requirements_with_provenance} with source passage · ${d.requirements_ai_proposed} AI-proposed`} />
              <Stat icon={UserCheck} label="Approved" value={`${d.requirements_approved} / ${d.requirements_total}`}
                hint="Only a human approval counts" tone={d.requirements_approved === d.requirements_total ? "green" : "amber"} />
              <Stat icon={Code} label="With implementation" value={d.requirements_with_implementation} hint={`${d.hve_tasks} HVE tasks linked`} />
              <Stat icon={CheckSquare} label="Acceptance criteria" value={d.criteria_total} hint={`${d.criteria_generated} AI-generated, pending review`} />
              <Link to="/consistency" className="block h-full rounded-xl transition duration-200 hover:-translate-y-px hover:shadow-(--shadow-raised) [&>div]:h-full">
                <Stat icon={Scales} label="Contradictions" value={d.contradictions} tone={d.contradictions ? "red" : "green"}
                  hint={`${d.unit_ambiguities} unit ambiguit${d.unit_ambiguities === 1 ? "y" : "ies"}`} />
              </Link>
              <Link to="/quality" className="block h-full rounded-xl transition duration-200 hover:-translate-y-px hover:shadow-(--shadow-raised) [&>div]:h-full">
                <Stat icon={ShieldCheck} label="Quality score" value={d.quality_average ?? "–"}
                  tone={d.quality_average == null ? undefined : d.quality_average >= 85 ? "green" : "amber"}
                  hint={`${d.quality_flagged} scoring below 85 · advisory`} />
              </Link>
              <Stat icon={SealCheck} label="Approvals" value={d.approvals_valid} tone={d.approvals_stale ? "red" : undefined}
                hint={`${d.approvals_stale} stale after a change`} />
              <Link to="/changes" className="block h-full rounded-xl transition duration-200 hover:-translate-y-px hover:shadow-(--shadow-raised) [&>div]:h-full">
                <Stat icon={GitPullRequest} label="Change requests" value={d.change_requests}
                  tone={d.impact_open ? "amber" : undefined} hint={`${d.impact_open} impact items awaiting review`} />
              </Link>
            </div>
          </section>

          <div className="mb-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
            <section className="card p-5 lg:col-span-1" aria-labelledby="st">
              <h2 id="st" className="text-sm font-semibold">Assurance status</h2>
              <div className="mt-4">
                <Bar parts={[
                  { value: d.status.green ?? 0, className: "bg-emerald-500", label: "Green" },
                  { value: d.status.amber ?? 0, className: "bg-amber-400", label: "Amber" },
                  { value: d.status.red ?? 0, className: "bg-red-500", label: "Red" },
                ]} />
              </div>
              <dl className="mt-4 grid grid-cols-3 gap-2 text-center">
                {(["green", "amber", "red"] as const).map((k) => (
                  <div key={k}>
                    <dt><StatusBadge status={k} /></dt>
                    <dd className="mt-1 text-xl font-semibold tabular-nums">{d.status[k] ?? 0}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-4 text-xs text-muted-foreground">
                Green needs an approved requirement, a verified implementation link and passing verified test evidence.
              </p>
            </section>

            <section className="card p-5" aria-labelledby="ta">
              <h2 id="ta" className="text-sm font-semibold">Test assurance</h2>
              <dl className="mt-3 space-y-2 text-sm">
                <Row k="Criteria with tests" v={`${d.criteria_with_tests} / ${d.criteria_total}`} />
                <Row k="Criteria with passing evidence" v={`${d.criteria_passing} / ${d.criteria_total}`} />
                <Row k="Tests" v={d.tests_total} />
              </dl>
              <Issue title="Missing tests" items={d.missing_tests} tone="red" />
              <Issue title="Failing tests" items={d.failing_tests} tone="red" />
              <Issue title="Orphan tests" items={d.orphan_tests.map((t) => t.split("::").pop() ?? t)} tone="amber" />
            </section>

            <section className="card p-5" aria-labelledby="tr">
              <h2 id="tr" className="text-sm font-semibold">Traceability</h2>
              <dl className="mt-3 space-y-2 text-sm">
                {["verified", "confirmed", "proposed", "rejected", "stale"].map((s) => (
                  <Row key={s} k={s} v={d.links_by_status[s] ?? 0} />
                ))}
              </dl>
              <Link to="/links" className="mt-4 inline-block text-sm font-medium text-secondary hover:underline">
                Review {d.links_by_status.proposed ?? 0} proposed links <ArrowRight size={14} aria-hidden className="inline" />
              </Link>
              <h3 className="mt-5 text-xs font-semibold uppercase text-muted-foreground">Findings</h3>
              <div className="mt-2 flex flex-wrap gap-2">
                {Object.entries(d.findings_by_severity).map(([sev, n]) => (
                  <span key={sev} className="flex items-center gap-1 text-sm"><SeverityBadge severity={sev} /> {n}</span>
                ))}
              </div>
            </section>
          </div>

          <section className="card overflow-hidden" aria-labelledby="rq">
            <div className="flex items-center justify-between px-5 py-3">
              <h2 id="rq" className="text-sm font-semibold">Requirements at a glance</h2>
              <Link to="/rtm" className="text-sm text-secondary hover:underline">Open matrix <ArrowRight size={14} aria-hidden className="inline" /></Link>
            </div>
            <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
              <table className="table-base">
                <thead><tr><th>Requirement</th><th>Status</th><th>Tests</th><th>Statement</th></tr></thead>
                <tbody>
                  {reqs.data?.map((r) => (
                    <tr key={r.requirement_id} className="hover:bg-muted">
                      <td className="whitespace-nowrap font-mono text-xs">
                        <Link to={`/requirements/${r.requirement_id}`} className="text-secondary hover:underline">{r.requirement_id}</Link>
                      </td>
                      <td><StatusBadge status={r.assurance_status} /></td>
                      <td className="whitespace-nowrap tabular-nums">{r.criteria_passing}/{r.criteria_with_tests}/{r.criteria_total}</td>
                      <td className="max-w-xl">{r.statement}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="px-5 py-2 text-xs text-muted-foreground">Tests column: criteria passing / criteria with tests / criteria total.</p>
          </section>
        </>
      )}
    </QueryState>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex justify-between">
      <dt className="text-muted-foreground first-letter:uppercase">{k}</dt>
      <dd className="font-semibold tabular-nums">{v}</dd>
    </div>
  );
}

function Issue({ title, items, tone }: { title: string; items: string[]; tone: "red" | "amber" }) {
  return (
    <div className="mt-4">
      <h3 className="text-xs font-semibold uppercase text-muted-foreground">{title} ({items.length})</h3>
      {items.length === 0 ? (
        <p className="mt-1 text-xs text-muted-foreground">None</p>
      ) : (
        <ul className="mt-1 space-y-0.5">
          {items.map((i) => (
            <li key={i} className={`font-mono text-xs ${tone === "red" ? "text-red-700 dark:text-red-400" : "text-amber-700 dark:text-amber-400"}`}>{i}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
