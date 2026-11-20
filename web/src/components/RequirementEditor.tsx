import { FloppyDisk, PencilSimple, Plus, Trash, X } from "@phosphor-icons/react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type CriterionDetail } from "../api/client";
import { useActor, useProject } from "../project";

function nextCriterionId(requirementId: string, existing: string[]): string {
  const m = requirementId.match(/^REQ-(\d+)$/);
  const prefix = m ? `AC-${m[1]}-` : `AC-${requirementId}-E`;
  for (let n = 1; n < 100; n++) {
    const id = `${prefix}${String(n).padStart(2, "0")}`;
    if (!existing.includes(id)) return id;
  }
  return `${prefix}99`;
}

/** Human edit of the current version. Saving creates a NEW version (the current one is kept as superseded)
 *  and runs the same impact analysis as a formal change request. */
export default function RequirementEditor({ requirementId, version, statement, criteria }: {
  requirementId: string; version: number; statement: string; criteria: CriterionDetail[];
}) {
  const { projectId } = useProject();
  const [actor, setActor] = useActor();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(statement);
  const [acs, setAcs] = useState<Record<string, string | null>>({});
  const [added, setAdded] = useState<{ id: string; text: string }[]>([]);
  const [reason, setReason] = useState("");
  const qc = useQueryClient();
  const navigate = useNavigate();
  const save = useMutation({
    mutationFn: () => {
      const changes: Record<string, string | null> = {};
      for (const c of criteria) {
        if (c.criterion_id in acs && acs[c.criterion_id] !== c.text) changes[c.criterion_id] = acs[c.criterion_id];
      }
      for (const a of added) if (a.text.trim()) changes[a.id] = a.text.trim();
      return api.editRequirement(projectId!, requirementId, { statement: text, criteria: changes, reason, actor: actor.trim(), version });
    },
    onSuccess: (d) => { qc.invalidateQueries(); navigate(`/changes/${d.cr_id}?applied=1`); },
  });

  if (!open) {
    return (
      <button className="btn-ghost" onClick={() => setOpen(true)}><PencilSimple size={16} aria-hidden /> Edit…</button>
    );
  }
  const sourceCriteria = criteria.filter((c) => c.origin === "source");
  const ids = [...criteria.map((c) => c.criterion_id), ...added.map((a) => a.id)];
  const valid = actor.trim().length >= 2 && reason.trim().length >= 3 && text.trim().length >= 5;
  return (
    <form className="mt-4 space-y-3 rounded-lg border border-border bg-muted/40 p-4" aria-label={`Edit ${requirementId}`}
      onSubmit={(e) => { e.preventDefault(); if (valid) save.mutate(); }}>
      <p className="text-xs text-muted-foreground">
        Saving creates v{version + 1}. v{version} is kept as superseded, its approvals become stale, and the impact of the edit
        is analysed like a change request.
      </p>
      <label className="block text-sm font-semibold">Statement
        <textarea className="field mt-1 min-h-20 w-full font-normal" value={text} onChange={(e) => setText(e.target.value)} required />
      </label>
      {sourceCriteria.map((c) => (
        <div key={c.criterion_id} className="flex items-start gap-2">
          <label className="min-w-0 flex-1 text-sm"><span className="font-mono text-xs font-semibold">{c.criterion_id}</span>
            <input className="field mt-1 w-full" value={acs[c.criterion_id] ?? c.text} disabled={acs[c.criterion_id] === null}
              onChange={(e) => setAcs({ ...acs, [c.criterion_id]: e.target.value })} />
          </label>
          <button type="button" className="btn-ghost mt-5" aria-label={acs[c.criterion_id] === null ? `Keep ${c.criterion_id}` : `Remove ${c.criterion_id}`}
            onClick={() => setAcs({ ...acs, [c.criterion_id]: acs[c.criterion_id] === null ? c.text : null })}>
            {acs[c.criterion_id] === null ? <X size={14} aria-hidden /> : <Trash size={14} aria-hidden />}
          </button>
        </div>
      ))}
      {added.map((a, n) => (
        <label key={a.id} className="block text-sm"><span className="font-mono text-xs font-semibold">{a.id} (new)</span>
          <input className="field mt-1 w-full" value={a.text} placeholder="Observable, testable outcome"
            onChange={(e) => setAdded(added.map((x, i) => (i === n ? { ...x, text: e.target.value } : x)))} />
        </label>
      ))}
      <button type="button" className="btn-ghost" onClick={() => setAdded([...added, { id: nextCriterionId(requirementId, ids), text: "" }])}>
        <Plus size={14} aria-hidden /> Add acceptance criterion
      </button>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-sm font-semibold">Reason for the change
          <input className="field mt-1 w-full font-normal" value={reason} onChange={(e) => setReason(e.target.value)} required />
        </label>
        <label className="text-sm font-semibold">Your name
          <input className="field mt-1 w-full font-normal" value={actor} onChange={(e) => setActor(e.target.value)} required />
        </label>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" className="btn-primary" disabled={!valid || save.isPending}>
          <FloppyDisk size={16} aria-hidden /> {save.isPending ? "Saving and analysing…" : `Save as v${version + 1}`}
        </button>
        <button type="button" className="btn-ghost" onClick={() => setOpen(false)} disabled={save.isPending}>Cancel</button>
      </div>
      {save.isError && <p role="alert" className="text-sm text-red-700 dark:text-red-400">{String(save.error)}</p>}
    </form>
  );
}
