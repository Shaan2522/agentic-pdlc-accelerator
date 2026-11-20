import { CheckCircle, Clock, Prohibit, SealCheck, XCircle, type Icon } from "@phosphor-icons/react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Approval, type ApprovalIn } from "../api/client";
import { useActor, useProject } from "../project";

const STATE: Record<string, { icon: Icon; cls: string; label: string }> = {
  approved: { icon: CheckCircle, cls: "text-emerald-700 dark:text-emerald-400", label: "approved" },
  stale: { icon: Clock, cls: "text-orange-700 dark:text-orange-400", label: "stale (content changed)" },
  rejected: { icon: XCircle, cls: "text-red-700 dark:text-red-400", label: "rejected" },
};
const ROLES: ApprovalIn["role"][] = ["product-owner", "business-analyst", "architect", "qa-lead", "security", "reviewer"];

/** Human approval of the CURRENT requirement version, bound to its content hash. */
export default function ApprovalPanel({ requirementId, version, reviewStatus, approvals }: {
  requirementId: string; version: number; reviewStatus: string; approvals: Approval[];
}) {
  const { projectId } = useProject();
  const [actor, setActor] = useActor();
  const [role, setRole] = useState<ApprovalIn["role"]>("product-owner");
  const [comment, setComment] = useState("");
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (decision: ApprovalIn["decision"]) =>
      api.approve(projectId!, requirementId, { decision, actor: actor.trim(), role, comment: comment || null, version }),
    onSuccess: () => { setComment(""); qc.invalidateQueries(); },
  });
  const disabled = actor.trim().length < 2 || m.isPending;
  return (
    <section className="card p-5" aria-labelledby="appr">
      <h2 id="appr" className="flex items-center gap-2 text-sm font-semibold"><SealCheck size={16} aria-hidden /> Review &amp; approval</h2>
      <p className="mt-1 text-xs text-muted-foreground">
        Approves v{version} exactly as shown (statement and criteria). Any later wording change makes the approval stale.
      </p>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <label className="text-xs text-muted-foreground">Reviewer
          <input className="field mt-0.5 w-full" value={actor} onChange={(e) => setActor(e.target.value)} placeholder="your name" />
        </label>
        <label className="text-xs text-muted-foreground">Role
          <select className="field mt-0.5 w-full" value={role} onChange={(e) => setRole(e.target.value as ApprovalIn["role"])}>
            {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
        <label className="text-xs text-muted-foreground sm:col-span-2">Comment (optional)
          <input className="field mt-0.5 w-full" value={comment} onChange={(e) => setComment(e.target.value)} />
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button className="btn-primary" disabled={disabled} onClick={() => m.mutate("approve")}><CheckCircle size={16} aria-hidden /> Approve v{version}</button>
        <button className="btn-ghost" disabled={disabled} onClick={() => m.mutate("reject")}><Prohibit size={16} aria-hidden /> Reject</button>
        <span className="text-xs text-muted-foreground">current: {reviewStatus}</span>
      </div>
      {m.isError && <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">{String(m.error)}</p>}
      {m.isSuccess && <p role="status" className="mt-2 text-sm text-emerald-700 dark:text-emerald-400">Decision recorded in the audit log.</p>}
      {approvals.length > 0 && (
        <ul className="mt-4 space-y-1.5 border-t border-border pt-3 text-sm">
          {[...approvals].reverse().map((a) => {
            const st = STATE[a.state] ?? STATE.approved;
            const I = st.icon;
            return (
              <li key={a.id} className="flex flex-wrap items-center gap-1.5">
                <span className={`inline-flex items-center gap-1 font-semibold ${st.cls}`}><I size={15} weight="fill" aria-hidden />{st.label}</span>
                <span>v{a.version} by {a.approver}</span>
                <span className="text-xs text-muted-foreground">({a.role}) · {new Date(a.decided_at).toLocaleString()}</span>
                {a.comment && <span className="w-full pl-5 text-xs text-muted-foreground">“{a.comment}”</span>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
