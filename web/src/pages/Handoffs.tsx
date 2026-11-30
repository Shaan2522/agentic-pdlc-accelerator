import { ArrowRight, ArrowsClockwise, FlowArrow, Info } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { StageSteps, VERDICT } from "../components/HandoffPanel";
import { QueryState } from "../components/NeedsIngestion";
import { PageHeader } from "../components/ui";
import { useProject } from "../project";

export default function Handoffs() {
  const { projectId } = useProject();
  const q = useQuery({
    queryKey: ["handoffs", projectId],
    queryFn: () => api.handoffs(projectId!),
    enabled: !!projectId,
    refetchInterval: (query) => (query.state.data?.some((h) => h.check_running) ? 5000 : false),
  });
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="HVE handoffs"
        subtitle={
          <>
            Change packages handed to HVE Core and where each one stands. The orchestrator follows HVE Core's RPI artifacts, re-ingests
            the repository and JUnit results, and checks each package's definition of done. Closing needs every check met; approvals and
            judgment calls stay with people.
          </>
        }
      />
      {q.data && q.data.length === 0 ? (
        <div className="card flex items-center gap-2 p-4 text-sm text-muted-foreground">
          <Info size={18} aria-hidden /> Nothing handed off yet. Open a change request on the Change impact page and hand it off to HVE Core.
        </div>
      ) : (
        <ul className="grid gap-3">
          {q.data?.map((h) => {
            const failing = h.checks.filter((c) => c.blocking && c.status !== "pass");
            const v = h.verdict ? VERDICT[h.verdict] : null;
            const VI = v?.icon;
            return (
              <li key={h.cr_id} className="card min-w-0 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="flex items-center gap-2 text-base font-semibold">
                    <FlowArrow size={18} aria-hidden /> {h.cr_id}
                    <span className="text-sm font-normal text-muted-foreground">{h.requirement_id} v{h.to_version}</span>
                  </h2>
                  {h.check_running ? (
                    <span className="inline-flex items-center gap-1.5 rounded-lg border border-border px-2 py-1 text-xs font-semibold">
                      <ArrowsClockwise size={14} aria-hidden className="motion-safe:animate-spin" /> Closure check running
                    </span>
                  ) : v && VI ? (
                    <span className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-xs font-semibold ${v.cls}`}>
                      <VI size={14} weight="fill" aria-hidden /> {v.label}
                    </span>
                  ) : <span className="text-xs text-muted-foreground">not checked yet</span>}
                </div>
                <div className="mt-2"><StageSteps stage={h.stage} /></div>
                {failing.length > 0 && (
                  <p className="mt-2 text-sm"><span className="font-semibold">Open: </span>{failing.map((c) => c.title).join(" · ")}</p>
                )}
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                  <span>Handed off by {h.created_by} · {new Date(h.created_at).toLocaleString()}{h.checked_at && ` · last check ${new Date(h.checked_at).toLocaleString()}`}</span>
                  <Link to={`/changes/${encodeURIComponent(h.cr_id)}`} className="inline-flex items-center gap-1 py-1 text-sm text-secondary hover:underline">
                    Open {h.cr_id} <ArrowRight size={14} aria-hidden />
                  </Link>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </QueryState>
  );
}
