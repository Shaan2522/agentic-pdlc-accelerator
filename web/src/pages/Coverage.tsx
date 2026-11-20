import { CheckCircle, Circle, MinusCircle, WarningCircle } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type RequirementCoverage } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { Meter, PageHeader, Stat } from "../components/ui";
import { useProject } from "../project";

const KINDS = ["positive", "negative", "boundary"] as const;

/** One cell per case kind: icon + text, so the state never depends on colour alone. */
function KindCell({ rc, kind }: { rc: RequirementCoverage; kind: (typeof KINDS)[number] }) {
  const k = rc.kinds[kind];
  const expected = kind === "positive" || (kind === "negative" && ["functional", "security"].includes(rc.req_type))
    || (kind === "boundary" && rc.has_threshold);
  if (!k.criteria.length) {
    return expected ? (
      <span className="inline-flex items-center gap-1 text-sm font-semibold text-red-700 dark:text-red-400">
        <WarningCircle size={16} weight="fill" aria-hidden /> missing
      </span>
    ) : (
      <span className="inline-flex items-center gap-1 text-sm text-muted-foreground"><Circle size={16} aria-hidden /> n/a</span>
    );
  }
  const allPassing = k.passing.length === k.criteria.length;
  const untested = k.tested.length === 0;
  const Icon = untested ? WarningCircle : allPassing ? CheckCircle : MinusCircle;
  const cls = untested ? "text-red-700 dark:text-red-400" : allPassing ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400";
  return (
    <div className={cls}>
      <span className="inline-flex items-center gap-1 whitespace-nowrap text-sm font-semibold">
        <Icon size={16} weight="fill" aria-hidden />
        {k.passing.length}/{k.criteria.length} passing
      </span>
      <div className="mt-0.5 font-mono text-[11px] text-muted-foreground">{k.criteria.join(", ")}</div>
    </div>
  );
}

export default function Coverage() {
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["coverage", projectId], queryFn: () => api.coverage(projectId!), enabled: !!projectId });
  const c = q.data;
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      {c && (
        <>
          <PageHeader
            title="Test coverage"
            subtitle="Which positive, negative and boundary cases each requirement's acceptance criteria cover, and whether linked tests pass. Pass/fail comes only from JUnit results."
          />
          <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="card p-4"><Meter value={c.criterion_coverage} label="Criteria with a linked test" /></div>
            <div className="card p-4"><Meter value={c.passing_coverage} label="Criteria with passing evidence" /></div>
            <Stat label="Tests" value={c.tests_total} hint={`${c.criteria_with_tests} of ${c.criteria_total} criteria tested`} />
            <Stat label="Orphan tests" value={c.orphan_tests.length} tone={c.orphan_tests.length ? "amber" : "green"}
              hint={c.orphan_tests.map((t) => t.split("::").pop()).join(", ") || "Every test verifies a criterion"} />
          </div>
          <div className="card overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
            <table className="table-base">
              <thead>
                <tr><th>Requirement</th><th>Type</th>{KINDS.map((k) => <th key={k}>{k} cases</th>)}<th>Gaps</th></tr>
              </thead>
              <tbody>
                {c.requirements.map((rc) => (
                  <tr key={rc.requirement_id}>
                    <td className="min-w-56">
                      <Link to={`/requirements/${rc.requirement_id}`} className="font-mono text-xs font-semibold text-secondary hover:underline">
                        {rc.requirement_id}
                      </Link>
                      <div className="mt-0.5 line-clamp-2 text-xs text-muted-foreground" title={rc.statement}>{rc.statement}</div>
                    </td>
                    <td className="whitespace-nowrap text-xs">{rc.req_type}{rc.has_threshold && <div className="text-muted-foreground">has a limit</div>}</td>
                    {KINDS.map((k) => <td key={k}><KindCell rc={rc} kind={k} /></td>)}
                    <td className="min-w-56 text-xs">
                      {rc.gaps.length === 0
                        ? <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400"><CheckCircle size={14} weight="fill" aria-hidden /> No gaps</span>
                        : <ul className="space-y-0.5">{rc.gaps.map((g) => <li key={g}>{g}</li>)}</ul>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">
            A boundary criterion that describes an accepted value also counts as a positive case. Negative cases are expected for functional and security requirements; boundary cases when the statement has a numeric limit.
          </p>
        </>
      )}
    </QueryState>
  );
}
