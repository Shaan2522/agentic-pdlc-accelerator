import {
  ArrowsClockwise,
  CaretRight,
  CheckCircle,
  Circle,
  FlowArrow,
  Info,
  UserCircle,
  Warning,
  XCircle,
  type Icon,
} from "@phosphor-icons/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api, type ClosureCheck, type Handoff } from "../api/client";
import { useProject } from "../project";

const PHASES: { id: string; label: string }[] = [
  { id: "handed-off", label: "Handed off" },
  { id: "research", label: "Research" },
  { id: "plan", label: "Plan" },
  { id: "changes", label: "Implement" },
  { id: "review", label: "Review" },
];

const CHECK: Record<ClosureCheck["status"], { icon: Icon; label: string; cls: string }> = {
  pass: { icon: CheckCircle, label: "Met", cls: "text-emerald-700 dark:text-emerald-400" },
  fail: { icon: XCircle, label: "Gap", cls: "text-red-700 dark:text-red-400" },
  human: { icon: UserCircle, label: "Needs a person", cls: "text-amber-700 dark:text-amber-400" },
  warn: { icon: Warning, label: "Advisory", cls: "text-amber-700 dark:text-amber-400" },
};

export const VERDICT: Record<string, { icon: Icon; label: string; cls: string }> = {
  closed: { icon: CheckCircle, label: "Closed: definition of done met", cls: "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200" },
  "awaiting-human": { icon: UserCircle, label: "Awaiting a human decision", cls: "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200" },
  open: { icon: XCircle, label: "Open: gaps remain", cls: "border-red-300 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950 dark:text-red-200" },
};

export function StageSteps({ stage }: { stage: Handoff["stage"] }) {
  const reached = PHASES.findIndex((p) => p.id === stage);
  return (
    <ol className="flex flex-wrap items-center gap-x-1 gap-y-2 text-xs" aria-label="HVE Core progress">
      {PHASES.map((p, i) => {
        const done = i <= reached;
        const I = done ? CheckCircle : Circle;
        return (
          <li key={p.id} className="flex items-center gap-1">
            <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 ${done ? "bg-secondary/10 font-semibold text-foreground" : "text-muted-foreground"}`}>
              <I size={14} weight={done ? "fill" : "regular"} aria-hidden className={done ? "text-secondary" : ""} />
              {p.label}
              <span className="sr-only">{done ? " (reached)" : " (not yet)"}</span>
            </span>
            {i < PHASES.length - 1 && <CaretRight size={12} aria-hidden className="text-muted-foreground" />}
          </li>
        );
      })}
    </ol>
  );
}

function CheckRow({ c }: { c: ClosureCheck }) {
  const meta = CHECK[c.status];
  const I = meta.icon;
  return (
    <li className="min-w-0 border-t border-border py-2 first:border-t-0">
      <div className="flex flex-wrap items-start gap-2">
        <span className={`inline-flex shrink-0 items-center gap-1 text-xs font-semibold ${meta.cls}`}>
          <I size={16} weight="fill" aria-hidden /> {meta.label}
        </span>
        <span className="min-w-0 text-sm font-medium">{c.title}</span>
        {!c.blocking && <span className="text-[11px] text-muted-foreground">(does not block closure)</span>}
      </div>
      {c.details.length > 0 && (
        <ul className="mt-1 list-disc space-y-0.5 break-words pl-6 text-xs text-muted-foreground">
          {c.details.map((d) => <li key={d}>{d}</li>)}
        </ul>
      )}
      {c.action && c.status !== "pass" && <p className="mt-1 pl-6 text-xs"><span className="font-semibold">Next: </span>{c.action}</p>}
    </li>
  );
}

export function HandoffPanel({ crId, actor }: { crId: string; actor: string }) {
  const { projectId } = useProject();
  const qc = useQueryClient();
  // The closure check runs in the background on the server (it re-ingests, which can take many minutes with a
  // rate-limited AI provider): poll while it runs, then refresh everything it may have changed.
  const q = useQuery({
    queryKey: ["handoff", projectId, crId],
    queryFn: () => api.handoff(projectId!, crId),
    enabled: !!projectId,
    refetchInterval: (query) => (query.state.data?.check_running ? 4000 : false),
  });
  const refresh = () => qc.invalidateQueries();
  const handOff = useMutation({ mutationFn: () => api.handOff(projectId!, crId, actor.trim()), onSuccess: refresh });
  const check = useMutation({
    mutationFn: () => api.closureCheck(projectId!, crId, actor.trim()),
    onSuccess: (data) => qc.setQueryData(["handoff", projectId, crId], data),
  });
  const h = q.data;
  const running = !!h?.check_running;
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) qc.invalidateQueries();
    wasRunning.current = running;
  }, [running, qc]);
  const noActor = actor.trim().length < 2;
  const error = handOff.error ?? check.error;

  return (
    <section aria-labelledby="handoff-h" className="card mb-6 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="handoff-h" className="flex items-center gap-2 text-base font-semibold"><FlowArrow size={18} aria-hidden /> HVE Core handoff and closure</h2>
          <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
            HVE Assurance hands the change package to HVE Core, follows its research, plan, implementation and review through the
            RPI artifacts that reference {crId}, then re-ingests and checks the definition of done against evidence. It never
            implements, approves or clears stale evidence itself.
          </p>
        </div>
        {!h ? (
          <button className="btn-secondary" disabled={noActor || handOff.isPending || q.isLoading} onClick={() => handOff.mutate()}>
            <FlowArrow size={16} aria-hidden /> {handOff.isPending ? "Handing off…" : "Hand off to HVE Core"}
          </button>
        ) : (
          <button className="btn-secondary" disabled={noActor || check.isPending || running} onClick={() => check.mutate()}>
            <ArrowsClockwise size={16} aria-hidden className={check.isPending || running ? "motion-safe:animate-spin" : ""} />
            {check.isPending || running ? "Re-ingesting and checking…" : "Run closure check"}
          </button>
        )}
      </div>
      {noActor && !running && <p className="mt-2 text-xs text-muted-foreground">Enter your name as reviewer above; every handoff and check is written to the audit log.</p>}
      {running && h && (
        <p role="status" className="mt-2 flex items-start gap-2 rounded-lg border border-border bg-muted px-3 py-2 text-sm">
          <Info size={18} aria-hidden className="mt-0.5 shrink-0" />
          <span>
            Closure check running since {h.check_started_at && new Date(h.check_started_at).toLocaleTimeString()}
            {h.check_started_by && <> (started by {h.check_started_by})</>}. It re-ingests the repository with the project's AI
            provider: about a minute with Azure, up to about 15 minutes with Groq. It keeps running on the server if you leave this
            page; the result appears here when it is done.
          </span>
        </p>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">{String(error)}</p>}
      {!running && h?.check_error && (
        <p role="alert" className="mt-2 flex items-start gap-2 text-sm text-red-700 dark:text-red-400">
          <XCircle size={18} weight="fill" aria-hidden className="mt-0.5 shrink-0" /> Last closure check failed: {h.check_error}
        </p>
      )}

      {h && (
        <div className="mt-4 grid gap-4">
          <div className="grid gap-2 text-sm sm:grid-cols-[auto_minmax(0,1fr)] sm:gap-x-4">
            <span className="text-muted-foreground">Progress</span><StageSteps stage={h.stage} />
            <span className="text-muted-foreground">Workspace</span><span className="break-all font-mono text-xs">{h.workspace}</span>
            <span className="text-muted-foreground">Handoff file</span><span className="break-all font-mono text-xs">{h.handoff_paths[0]}</span>
            <span className="text-muted-foreground">Handed off</span><span>by {h.created_by} · {new Date(h.created_at).toLocaleString()}</span>
          </div>

          {h.verdict ? (
            <div>
              {(() => {
                const v = VERDICT[h.verdict];
                const I = v.icon;
                return (
                  <p role="status" className={`flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2 text-sm font-semibold ${v.cls}`}>
                    <I size={18} weight="fill" aria-hidden /> {v.label}
                    <span className="font-normal">· checked by {h.checked_by} · {h.checked_at && new Date(h.checked_at).toLocaleString()}</span>
                  </p>
                );
              })()}
              <ul className="mt-2" aria-label="Closure checks">{h.checks.map((c) => <CheckRow key={c.id} c={c} />)}</ul>
            </div>
          ) : (
            <p className="flex items-center gap-2 text-sm text-muted-foreground"><Info size={16} aria-hidden /> Not checked yet. Run the closure check once HVE Core has worked on the handoff.</p>
          )}

          <details className="rounded-lg border border-dashed border-border px-3 py-2 text-xs text-muted-foreground">
            <summary className="cursor-pointer font-semibold">Demo only: simulated HVE Core</summary>
            <p className="mt-1">HVE Core runs as Copilot agents in VS Code. Without it, this command applies a prepared change set in its place:</p>
            <code className="mt-1 block break-all rounded bg-muted px-2 py-1 font-mono">{h.simulator_command}</code>
          </details>
        </div>
      )}
    </section>
  );
}
