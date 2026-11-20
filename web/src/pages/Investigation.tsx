import {
  ArrowCounterClockwise,
  ArrowSquareOut,
  Check,
  CheckCircle,
  DownloadSimple,
  MagnifyingGlass,
  Prohibit,
  Question,
  SealCheck,
  WarningCircle,
  XCircle,
  type Icon,
} from "@phosphor-icons/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, type AgentProposal, type ProposalDecision } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { LinkBadge, PageHeader, Pill } from "../components/ui";
import { useActor, useProject } from "../project";

const VERDICT: Record<string, { icon: Icon; label: string; cls: string }> = {
  supports: { icon: CheckCircle, label: "Evidence supports the link", cls: "text-emerald-700 dark:text-emerald-400" },
  contradicts: { icon: XCircle, label: "Evidence contradicts the link", cls: "text-red-700 dark:text-red-400" },
  insufficient: { icon: Question, label: "Evidence insufficient", cls: "text-amber-700 dark:text-amber-400" },
  draft: { icon: MagnifyingGlass, label: "Draft test", cls: "text-primary" },
  "matches-criterion": { icon: CheckCircle, label: "Matches a criterion", cls: "text-emerald-700 dark:text-emerald-400" },
  "no-matching-criterion": { icon: Question, label: "No criterion describes it", cls: "text-amber-700 dark:text-amber-400" },
};

export function Verdict({ verdict }: { verdict: string }) {
  const v = VERDICT[verdict] ?? { icon: Question, label: verdict, cls: "text-muted-foreground" };
  const I = v.icon;
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-semibold ${v.cls}`}>
      <I size={14} weight="fill" aria-hidden /> {v.label}
    </span>
  );
}

function Checked({ ok, yes, no }: { ok: boolean; yes: string; no: string }) {
  return ok ? (
    <span className="inline-flex items-center gap-1 text-xs text-emerald-700 dark:text-emerald-400"><SealCheck size={14} weight="fill" aria-hidden /> {yes}</span>
  ) : (
    <span className="inline-flex items-center gap-1 text-xs text-amber-700 dark:text-amber-400"><WarningCircle size={14} weight="fill" aria-hidden /> {no}</span>
  );
}

function Evidence({ p }: { p: AgentProposal }) {
  if (p.evidence.length === 0) return <p className="mt-2 text-xs text-muted-foreground">No passages cited.</p>;
  return (
    <ul className="mt-2 grid gap-1.5">
      {p.evidence.map((e, i) => (
        <li key={i} className="min-w-0 rounded border border-border p-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <code className="break-all font-mono text-[11px] text-muted-foreground">
              {e.path}:{e.line_start}{e.line_end && e.line_end !== e.line_start ? `-${e.line_end}` : ""}
            </code>
            <Checked ok={e.verified} yes="found at these lines" no={e.reason ?? "not verified"} />
          </div>
          <p className="mt-1 break-words font-mono text-[11px] text-foreground">{e.quote}</p>
        </li>
      ))}
    </ul>
  );
}

function StatusPill({ p }: { p: AgentProposal }) {
  const tone = p.status === "proposed" ? "violet" : p.status === "accepted" ? "brand" : "slate";
  return <Pill tone={tone}>{p.status}{p.decided_by ? ` by ${p.decided_by}` : ""}</Pill>;
}

function Decide({ p, disabled, onDecide }: { p: AgentProposal; disabled: boolean; onDecide: (d: ProposalDecision["decision"]) => void }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {p.status !== "accepted" && <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => onDecide("accept")}><Check size={14} weight="bold" aria-hidden /> Accept</button>}
      {p.status !== "dismissed" && <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => onDecide("dismiss")}><Prohibit size={14} aria-hidden /> Dismiss</button>}
      {p.status !== "proposed" && <button className="btn-ghost !px-2 !py-1 text-xs" disabled={disabled} onClick={() => onDecide("reset")}><ArrowCounterClockwise size={14} aria-hidden /> Reset</button>}
    </div>
  );
}

function Header({ p, children }: { p: AgentProposal; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0">
        <h3 className="break-all font-mono text-xs font-semibold">{p.title}</h3>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1"><Verdict verdict={p.verdict} />{children}</div>
      </div>
      <StatusPill p={p} />
    </div>
  );
}

export default function Investigation() {
  const { projectId } = useProject();
  const [actor, setActor] = useActor();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["agent-proposals", projectId], queryFn: () => api.agentProposals(projectId!), enabled: !!projectId });
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: number; decision: ProposalDecision["decision"] }) =>
      api.decideProposal(projectId!, id, { decision, actor: actor.trim(), comment: null }),
    onSuccess: () => qc.invalidateQueries(),
  });
  const disabled = actor.trim().length < 2 || decide.isPending;
  const of = (kind: string) => (q.data ?? []).filter((p) => p.kind === kind);
  const links = of("link-assessment");
  const stubs = of("test-stub");
  const orphans = of("orphan-test");
  const runId = q.data?.find((p) => p.agent_run_id)?.agent_run_id;

  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="Trace investigation"
        subtitle={
          <>
            The trace-investigator agent reads tests, HVE plans and code with read-only tools and <strong>proposes</strong>.
            Every cited passage is checked against the file at the cited lines, and draft tests are checked for syntax, the
            criterion ID and imports. Nothing here changes a link or the repository: links are confirmed in Link review, and
            accepted draft tests go to HVE Core to implement.
            {runId && <> <Link className="text-primary underline" to={`/agents/${runId}`}>View the agent trace</Link>.</>}
          </>
        }
        actions={
          <label className="flex items-center gap-2 text-sm"><span className="text-muted-foreground">Reviewer</span>
            <input className="field w-36" value={actor} onChange={(e) => setActor(e.target.value)} placeholder="your name" /></label>
        }
      />
      {decide.isError && <p role="alert" className="mb-3 text-sm text-red-700 dark:text-red-400">{String(decide.error)}</p>}
      {q.data && q.data.length === 0 && (
        <div className="card p-4 text-sm text-muted-foreground">No open items were investigated. The agent runs during ingestion when there are proposed links, untested criteria or orphan tests.</div>
      )}

      {links.length > 0 && (
        <section aria-labelledby="links-h" className="mb-6">
          <h2 id="links-h" className="mb-2 text-base font-semibold">Proposed links ({links.length})</h2>
          <div className="grid gap-3 lg:grid-cols-2">
            {links.map((p) => (
              <article key={p.id} className="card min-w-0 p-4">
                <Header p={p}><Checked ok={p.verified} yes="evidence verified" no="evidence not verified" /></Header>
                <p className="mt-2 text-sm">{p.rationale}</p>
                <Evidence p={p} />
                <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  Link status: {p.link_status ? <LinkBadge status={p.link_status} /> : "no longer open"}
                  <Link to="/links" className="inline-flex items-center gap-1 py-1 text-primary underline">
                    Decide in Link review <ArrowSquareOut size={12} aria-hidden />
                  </Link>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      {stubs.length > 0 && (
        <section aria-labelledby="stubs-h" className="mb-6">
          <h2 id="stubs-h" className="mb-2 text-base font-semibold">Draft tests for untested criteria ({stubs.length})</h2>
          <div className="grid gap-3">
            {stubs.map((p) => (
              <article key={p.id} className="card min-w-0 p-4">
                <Header p={p}>
                  <Checked ok={p.verified} yes="all checks passed" no="some checks failed" />
                  {p.implementation_found === false && <span className="text-xs text-muted-foreground">no implementation found</span>}
                </Header>
                <p className="mt-2 text-sm">
                  {p.requirement_id && <Link className="font-mono text-xs text-primary underline" to={`/requirements/${encodeURIComponent(p.requirement_id)}`}>{p.requirement_id}</Link>}{" "}
                  {p.criterion_text}
                </p>
                <p className="mt-1 text-sm text-muted-foreground">{p.rationale}</p>
                <ul className="mt-2 grid gap-1 sm:grid-cols-2">
                  {(p.checks ?? []).map((c) => (
                    <li key={c.check} className="min-w-0 break-words">
                      <Checked ok={c.ok} yes={c.check} no={`${c.check}${c.detail ? `: ${c.detail}` : ""}`} />
                    </li>
                  ))}
                </ul>
                <p className="mt-2 font-mono text-[11px] text-muted-foreground">{p.file}</p>
                <pre tabIndex={0} aria-label={`Draft test for ${p.criterion_id}`}
                  className="mt-1 max-h-80 overflow-auto rounded bg-muted p-3 font-mono text-[11px]">{p.code}</pre>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                  <Decide p={p} disabled={disabled} onDecide={(d) => decide.mutate({ id: p.id, decision: d })} />
                  <a className="inline-flex items-center gap-1 py-1 text-xs text-primary underline" href={api.draftUrl(projectId!, p.id)}>
                    <DownloadSimple size={14} aria-hidden /> Download draft
                  </a>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      {orphans.length > 0 && (
        <section aria-labelledby="orphans-h">
          <h2 id="orphans-h" className="mb-2 text-base font-semibold">Orphan tests ({orphans.length})</h2>
          <div className="grid gap-3 lg:grid-cols-2">
            {orphans.map((p) => (
              <article key={p.id} className="card min-w-0 p-4">
                <Header p={p}>{p.criterion_id && <code className="font-mono text-xs">{p.criterion_id}</code>}</Header>
                <p className="mt-2 text-sm">{p.rationale}</p>
                <Evidence p={p} />
                <div className="mt-3"><Decide p={p} disabled={disabled} onDecide={(d) => decide.mutate({ id: p.id, decision: d })} /></div>
              </article>
            ))}
          </div>
        </section>
      )}
      {actor.trim().length < 2 && (q.data?.length ?? 0) > 0 && (
        <p className="mt-4 text-sm text-muted-foreground">Enter your name as reviewer to accept or dismiss proposals. Every decision is written to the audit log.</p>
      )}
    </QueryState>
  );
}
