import { ArrowsClockwise, CheckCircle, Info, LockSimple, Flask, XCircle } from "@phosphor-icons/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type EvaluationDataset, type EvaluationResult } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { ErrorBox, PageHeader, Pill } from "../components/ui";

function TargetState({ met }: { met: boolean | null | undefined }) {
  if (met === null || met === undefined) return null;
  return met ? (
    <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-800 dark:text-emerald-300">
      <CheckCircle size={14} weight="fill" aria-hidden /> met
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-xs font-semibold text-red-800 dark:text-red-300">
      <XCircle size={14} weight="fill" aria-hidden /> missed
    </span>
  );
}

function ResultCard({ r, kind }: { r: EvaluationResult; kind: "first" | "latest" }) {
  return (
    <section className="card min-w-0 p-4" aria-label={`${r.provider} ${kind === "first" ? "first run" : "latest run"}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold">
          {r.provider}
          {r.model && <span className="ml-1 text-sm font-normal text-muted-foreground">{r.model}</span>}
        </h3>
        {r.all_targets_met ? (
          <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-2 py-1 text-xs font-semibold text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
            <CheckCircle size={14} weight="fill" aria-hidden /> All targets met
          </span>
        ) : (
          <span className="inline-flex items-center gap-1.5 rounded-lg border border-red-300 bg-red-50 px-2 py-1 text-xs font-semibold text-red-900 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
            <XCircle size={14} weight="fill" aria-hidden /> Targets missed
          </span>
        )}
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        {kind === "first" ? "First run, recorded before any change" : "Latest run"}
        {r.evaluated_at && ` · ${new Date(r.evaluated_at).toLocaleString()}`}
        {r.llm_calls > 0 && ` · ${r.llm_calls} LLM calls`}
      </p>
      <dl className="mt-3 divide-y divide-border text-sm">
        {r.rows.map((row) => (
          <div key={row.label} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 py-1.5">
            <dt className={row.target ? "font-semibold" : ""}>
              {row.label}
              {row.target && <span className="ml-1 text-xs font-normal text-muted-foreground">target {row.target}</span>}
            </dt>
            <dd className="flex items-center gap-2 tabular-nums">
              {row.value} <TargetState met={row.met} />
            </dd>
          </div>
        ))}
      </dl>
      {(r.impact_missed.length > 0 || r.impact_unexpected.length > 0) && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer py-1 text-secondary">Impact differences from the ground truth</summary>
          {r.impact_missed.length > 0 && (
            <p className="mt-1 break-words"><span className="font-semibold">Missed: </span>{r.impact_missed.join(" · ")}</p>
          )}
          {r.impact_unexpected.length > 0 && (
            <p className="mt-1 break-words"><span className="font-semibold">Not in the ground truth: </span>{r.impact_unexpected.join(" · ")}</p>
          )}
        </details>
      )}
    </section>
  );
}

function DatasetBlock({ d }: { d: EvaluationDataset }) {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.runEvaluation(d.name),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["evaluation"] }),
  });
  return (
    <section className="grid gap-3" aria-labelledby={`ds-${d.name}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={`ds-${d.name}`} className="flex flex-wrap items-center gap-2 text-lg font-semibold">
          {d.held_out ? <LockSimple size={20} aria-hidden /> : <Flask size={20} aria-hidden />}
          {d.name}
          {d.held_out ? <Pill tone="violet">Held-out: authored blind</Pill> : <Pill>Development dataset</Pill>}
        </h2>
        <button type="button" className="btn-secondary" onClick={() => run.mutate()} disabled={run.isPending}>
          <ArrowsClockwise size={16} aria-hidden /> {run.isPending ? "Running…" : "Run offline evaluation"}
        </button>
      </div>
      <p className="text-sm text-muted-foreground">
        Ground truth frozen {d.frozen ?? "(date not recorded)"} · sha256 <code className="break-all">{d.ground_truth_sha256.slice(0, 12)}</code>
        {d.held_out &&
          " · The first run per provider is kept in git and never overwritten: it is the honest held-out score. Later runs may reflect fixes made after seeing it."}
      </p>
      {run.error && <ErrorBox error={run.error} />}
      {d.first_runs.length === 0 && d.latest.length === 0 ? (
        <div className="card flex items-center gap-2 p-4 text-sm text-muted-foreground">
          <Info size={18} aria-hidden /> No results yet. Run the offline evaluation, or <code>python eval/evaluate.py --dataset data/{d.name}</code>.
        </div>
      ) : (
        <div className="grid gap-3 lg:grid-cols-2 2xl:grid-cols-3">
          {d.first_runs.map((r) => <ResultCard key={`first-${r.provider}`} r={r} kind="first" />)}
          {d.latest
            .filter((r) => !d.first_runs.some((f) => f.provider === r.provider && f.evaluated_at === r.evaluated_at))
            .map((r) => <ResultCard key={`latest-${r.provider}`} r={r} kind="latest" />)}
        </div>
      )}
    </section>
  );
}

export default function Evaluation() {
  const q = useQuery({ queryKey: ["evaluation"], queryFn: api.evaluation });
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="Evaluation"
        subtitle={
          <>
            Scores against hand-written ground truth (metric definitions in docs/metrics.md). The development dataset was written by the same
            team as the system. The held-out dataset was written blind, without reading the system's code or seeing its output, and its
            ground truth was committed before the system first ran on it. Only the offline provider runs from here; LLM providers run from the
            command line.
          </>
        }
      />
      <div className="grid gap-8">
        {q.data?.map((d) => <DatasetBlock key={d.name} d={d} />)}
      </div>
    </QueryState>
  );
}
