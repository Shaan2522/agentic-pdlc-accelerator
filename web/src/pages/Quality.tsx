import { Lightbulb, Question, Robot, Ruler } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { PageHeader, Pill, SeverityBadge } from "../components/ui";
import { useProject } from "../project";

function ScoreBadge({ score }: { score: number }) {
  const tone = score >= 85 ? "bg-emerald-50 text-emerald-800 ring-emerald-600/25 dark:bg-emerald-950 dark:text-emerald-300"
    : score >= 60 ? "bg-amber-50 text-amber-900 ring-amber-600/30 dark:bg-amber-950 dark:text-amber-300"
      : "bg-red-50 text-red-800 ring-red-600/25 dark:bg-red-950 dark:text-red-300";
  return (
    <span className={`inline-flex min-w-14 shrink-0 flex-col items-center self-start rounded-lg px-2 py-1 ring-1 ring-inset ${tone}`}>
      <span className="font-heading text-lg font-semibold leading-none tabular-nums">{score}</span>
      <span className="text-[10px] font-semibold uppercase">score</span>
    </span>
  );
}

export default function Quality() {
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["quality", projectId], queryFn: () => api.quality(projectId!), enabled: !!projectId });
  const [onlyIssues, setOnlyIssues] = useState(true);
  const rows = (q.data ?? []).filter((r) => !onlyIssues || r.issues.length > 0);
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="Requirement quality"
        subtitle="Advisory checks for clarity, measurability, atomicity and testability before work goes to HVE Core. A score never decides whether a business requirement is valid."
        actions={
          <label className="inline-flex items-center gap-2 text-sm">
            <input type="checkbox" className="h-4 w-4 accent-[var(--color-primary)]" checked={onlyIssues} onChange={(e) => setOnlyIssues(e.target.checked)} />
            Only requirements with issues
          </label>
        }
      />
      <ul className="grid gap-3">
        {rows.map((r) => (
          <li key={r.requirement_id} className="card p-4">
            <div className="flex gap-4">
              <ScoreBadge score={r.score} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Link to={`/requirements/${r.requirement_id}`} className="font-mono text-sm font-semibold text-secondary hover:underline">{r.requirement_id}</Link>
                  <span className="text-xs text-muted-foreground">v{r.version}</span>
                  {r.sources.map((s) => (
                    <Pill key={s} tone={s === "rules" ? "slate" : "violet"}>{s === "rules" ? "rule checks" : `AI review · ${s}`}</Pill>
                  ))}
                </div>
                <p className="mt-1 text-sm">{r.statement}</p>
                {r.issues.length > 0 && (
                  <ul className="mt-3 space-y-1.5">
                    {r.issues.map((i, n) => (
                      <li key={`${i.rule}-${n}`} className="grid gap-1 text-sm sm:grid-cols-[auto_12rem_1fr] sm:items-start sm:gap-2">
                        <span className="flex items-center gap-2 sm:contents">
                          <SeverityBadge severity={i.severity} />
                          <span className="inline-flex items-center gap-1 font-mono text-xs text-muted-foreground">
                            {i.source === "ai" ? <Robot size={14} aria-label="AI-proposed issue" /> : <Ruler size={14} aria-label="Rule-based issue" />}
                            {i.rule}
                          </span>
                        </span>
                        <span className="min-w-0 break-words">
                          {i.message}
                          {i.evidence && <span className="ml-1 rounded bg-yellow-100 px-1 text-[13px] [overflow-wrap:anywhere] dark:bg-yellow-900/40">“{i.evidence}”</span>}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                {r.questions.length > 0 && (
                  <div className="mt-3">
                    <div className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground"><Question size={14} aria-hidden /> Clarifying questions</div>
                    <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">{r.questions.map((x) => <li key={x}>{x}</li>)}</ul>
                  </div>
                )}
                {r.suggested_rewrite && (
                  <div className="mt-3 rounded-lg border border-violet-200 bg-violet-50 px-3 py-2 text-sm dark:border-violet-900 dark:bg-violet-950">
                    <div className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-violet-800 dark:text-violet-300">
                      <Lightbulb size={14} aria-hidden /> Suggested rewrite (AI proposal, needs review)
                    </div>
                    <p className="mt-1">{r.suggested_rewrite}</p>
                  </div>
                )}
              </div>
            </div>
          </li>
        ))}
        {rows.length === 0 && <p className="text-sm text-muted-foreground">No quality issues detected.</p>}
      </ul>
    </QueryState>
  );
}
