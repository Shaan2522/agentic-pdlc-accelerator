import {
  ChatCircleText,
  CheckCircle,
  CircleHalf,
  Info,
  PaperPlaneTilt,
  Robot,
  Wrench,
  WarningCircle,
  XCircle,
  type Icon,
} from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, type AgentRun, type AgentStep } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { Loading, PageHeader, Pill } from "../components/ui";
import { useProject } from "../project";

const RUN_STATUS: Record<string, { icon: Icon; cls: string; label: string }> = {
  completed: { icon: CheckCircle, label: "Completed", cls: "text-emerald-700 dark:text-emerald-400" },
  incomplete: { icon: CircleHalf, label: "Incomplete", cls: "text-amber-700 dark:text-amber-400" },
  failed: { icon: XCircle, label: "Failed", cls: "text-red-700 dark:text-red-400" },
};

function RunStatus({ status }: { status: string }) {
  const s = RUN_STATUS[status] ?? { icon: Info, label: status, cls: "text-muted-foreground" };
  const I = s.icon;
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-semibold ${s.cls}`}>
      <I size={14} weight="fill" aria-hidden /> {s.label}
    </span>
  );
}

const STEP: Record<string, { icon: Icon; label: string }> = {
  reasoning: { icon: ChatCircleText, label: "Reasoning" },
  tool_call: { icon: Wrench, label: "Tool call" },
  submit: { icon: PaperPlaneTilt, label: "Submission" },
  error: { icon: WarningCircle, label: "Rejected" },
  note: { icon: Info, label: "Note" },
};

function pretty(text: string | null | undefined): string {
  if (!text) return "";
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

function Step({ step }: { step: AgentStep }) {
  const s = STEP[step.kind] ?? STEP.note;
  const I = s.icon;
  const tone = step.kind === "error" ? "text-red-700 dark:text-red-400" : step.kind === "submit" ? "text-primary" : "text-muted-foreground";
  return (
    <li className="relative grid grid-cols-[28px_minmax(0,1fr)] gap-3">
      <span className={`mt-0.5 flex h-7 w-7 items-center justify-center rounded-full bg-muted ${tone}`}>
        <I size={15} aria-hidden />
      </span>
      <div className="min-w-0 pb-4">
        <p className="text-xs font-semibold text-muted-foreground">
          {step.n}. {s.label}
          {step.tool && step.kind !== "submit" && <code className="ml-1.5 rounded bg-muted px-1 font-mono text-[11px] text-foreground">{step.tool}</code>}
          {step.ms > 0 && <span className="ml-1.5 font-normal">{step.ms} ms</span>}
        </p>
        {step.kind === "tool_call" && step.args && Object.keys(step.args).length > 0 && (
          <p className="mt-0.5 break-words font-mono text-[11px] text-foreground">
            {Object.entries(step.args).map(([k, v]) => {
              const t = typeof v === "string" ? `"${v}"` : JSON.stringify(v);
              return `${k}: ${t.length > 140 ? `${t.slice(0, 140)}…` : t}`;
            }).join(", ")}
          </p>
        )}
        {step.content && <p className="mt-1 whitespace-pre-wrap break-words text-sm text-foreground">{step.content}</p>}
        {step.args && Object.keys(step.args).length > 0 && (
          <details className="mt-1.5" open={step.kind === "submit"}>
            <summary className="cursor-pointer py-1 text-xs text-muted-foreground">{step.kind === "submit" ? "Submitted" : "Arguments"}</summary>
            <pre tabIndex={0} className="mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-2 font-mono text-[11px]">{JSON.stringify(step.args, null, 2)}</pre>
          </details>
        )}
        {step.result && (
          <details className="mt-1.5">
            <summary className="cursor-pointer py-1 text-xs text-muted-foreground">{step.kind === "error" ? "Message returned to the agent" : "Result returned to the agent"}</summary>
            <pre tabIndex={0} className="mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-2 font-mono text-[11px]">{pretty(step.result)}</pre>
          </details>
        )}
      </div>
    </li>
  );
}

function RunDetail({ projectId, runId }: { projectId: string; runId: string }) {
  const q = useQuery({ queryKey: ["agent-run", projectId, runId], queryFn: () => api.agentRun(projectId, runId) });
  if (q.isLoading) return <Loading label="Loading trace…" />;
  if (q.error || !q.data) return <p role="alert" className="text-sm text-red-700 dark:text-red-400">Could not load this agent run.</p>;
  const r = q.data;
  return (
    <section className="card min-w-0 p-4" aria-labelledby="trace-h">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 id="trace-h" className="text-base font-semibold">{r.agent} <span className="font-mono text-xs font-normal text-muted-foreground">{r.id}</span></h2>
        <RunStatus status={r.status} />
      </div>
      <dl className="mb-4 grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
        <div className="min-w-0"><dt className="inline text-muted-foreground">Goal: </dt><dd className="inline break-words">{r.goal}</dd></div>
        <div className="min-w-0"><dt className="inline text-muted-foreground">Brain: </dt><dd className="inline break-words font-mono text-xs">{r.brain}</dd></div>
        <div><dt className="inline text-muted-foreground">Tool calls: </dt><dd className="inline">{r.tool_calls}</dd></div>
        <div><dt className="inline text-muted-foreground">LLM calls: </dt><dd className="inline">{r.llm_calls} ({r.cache_hits} from cache, {r.tokens.toLocaleString()} tokens)</dd></div>
      </dl>
      {r.error && <p role="alert" className="mb-3 text-sm text-red-700 dark:text-red-400">{r.error}</p>}
      <div className="mb-4 rounded border border-border p-3 text-sm">
        <p className="font-semibold">Outcome</p>
        {r.agent === "impact-analyst" ? (
          <p className="mt-1">
            {r.added.length > 0 ? (
              <>Proposed {r.added.length} additional impact item{r.added.length === 1 ? "" : "s"} outside the trace graph for{" "}
                <Link className="text-primary underline" to={`/changes/${encodeURIComponent(r.subject ?? "")}`}>{r.subject}</Link>:{" "}
                <span className="font-mono text-xs">{r.added.join(", ")}</span>. Each cites a passage that was verified in the file,
                is labelled agent-proposed and waits for a human decision.</>
            ) : <>No additional impact found for {r.subject}.</>}
            {((r.summary ?? {}).dropped ?? 0) > 0 && <> {(r.summary ?? {}).dropped} submitted item(s) failed verification and were dropped.</>}
            {r.notes ? <span className="block text-muted-foreground">Agent notes: {r.notes}</span> : null}
          </p>
        ) : Object.keys(r.summary ?? {}).length > 0 ? (
          <p className="mt-1">
            Assessed {(r.summary ?? {})["link-assessment"] ?? 0} proposed link(s), drafted {(r.summary ?? {})["test-stub"] ?? 0} test(s) for
            untested criteria and reviewed {(r.summary ?? {})["orphan-test"] ?? 0} orphan test(s)
            {((r.summary ?? {}).dropped ?? 0) > 0 && <>; {(r.summary ?? {}).dropped} submitted item(s) failed the deterministic checks and were dropped</>}.
            Each proposal waits for a human decision:{" "}
            <Link className="text-primary underline" to="/investigation">Trace investigation</Link>.
            {r.notes ? <span className="block text-muted-foreground">Agent notes: {r.notes}</span> : null}
          </p>
        ) : r.added.length > 0 ? (
          <p className="mt-1">
            Proposed {r.added.length} missed requirement{r.added.length === 1 ? "" : "s"}, each re-verified against the source and waiting for
            human review:{" "}
            {r.added.map((id, i) => (
              <span key={id}>{i > 0 && ", "}<Link className="font-mono text-xs text-primary underline" to={`/requirements/${encodeURIComponent(id)}`}>{id}</Link></span>
            ))}
          </p>
        ) : (
          <p className="mt-1 text-muted-foreground">Nothing added.{r.notes ? ` Agent notes: ${r.notes}` : ""}</p>
        )}
      </div>
      <h3 className="mb-2 text-sm font-semibold">Trace ({r.steps.length} steps)</h3>
      <ol className="list-none p-0">
        {r.steps.map((s) => <Step key={s.n} step={s} />)}
      </ol>
    </section>
  );
}

function RunCard({ run, active }: { run: AgentRun; active: boolean }) {
  return (
    <Link
      to={`/agents/${run.id}`}
      aria-current={active ? "page" : undefined}
      className={`block rounded border p-3 text-sm hover:bg-muted ${active ? "border-primary bg-primary/5" : "border-border"}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">{run.agent}</span>
        <RunStatus status={run.status} />
      </div>
      <p className="mt-1 break-words text-xs text-muted-foreground">{run.subject ?? run.goal}</p>
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        <Pill>{run.brain}</Pill>
        <Pill>{run.tool_calls} tool calls</Pill>
        {run.added.length > 0 && <Pill tone="violet">{run.added.length} proposed</Pill>}
        {Object.keys(run.summary ?? {}).length > 0 && (
          <Pill tone="violet">{((run.summary ?? {})["link-assessment"] ?? 0) + ((run.summary ?? {})["test-stub"] ?? 0) + ((run.summary ?? {})["orphan-test"] ?? 0)} proposals</Pill>
        )}
      </div>
      <p className="mt-1 text-[11px] text-muted-foreground">{new Date(run.started_at).toLocaleString()}</p>
    </Link>
  );
}

export default function Agents() {
  const { projectId } = useProject();
  const { runId } = useParams();
  const q = useQuery({ queryKey: ["agent-runs", projectId], queryFn: () => api.agentRuns(projectId!), enabled: !!projectId });
  const selected = runId ?? q.data?.[0]?.id;
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="Agent runs"
        subtitle={
          <>
            Agents investigate with read-only tools and <strong>propose</strong>. Everything they submit is re-checked by the same
            deterministic verifiers as any other proposal and waits for a human decision. Each run is bounded by step and tool-call
            budgets, and the full trace is kept.
          </>
        }
      />
      {q.data && q.data.length === 0 ? (
        <div className="card flex items-center gap-2 p-4 text-sm text-muted-foreground">
          <Robot size={18} aria-hidden /> No agent runs yet. Agents run during ingestion.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
          <nav aria-label="Agent runs" className="grid content-start gap-2">
            {q.data?.map((r) => <RunCard key={r.id} run={r} active={r.id === selected} />)}
          </nav>
          {projectId && selected && <RunDetail projectId={projectId} runId={selected} />}
        </div>
      )}
    </QueryState>
  );
}
