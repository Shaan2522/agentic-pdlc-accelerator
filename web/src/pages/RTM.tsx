import { DownloadSimple } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { QueryState } from "../components/NeedsIngestion";
import { LinkBadge, Outcome, PageHeader, StatusBadge } from "../components/ui";
import { useProject } from "../project";

const split = (v: string) => (v === "-" ? [] : v.split("; "));

export default function RTM() {
  const { projectId } = useProject();
  const q = useQuery({ queryKey: ["rtm", projectId], queryFn: () => api.rtm(projectId!), enabled: !!projectId });
  const [status, setStatus] = useState("all");
  const [search, setSearch] = useState("");
  const rows = useMemo(
    () =>
      (q.data ?? []).filter(
        (r) =>
          (status === "all" || r.assurance_status === status) &&
          `${r.requirement_id} ${r.criterion_id} ${r.criterion} ${r.test_cases}`.toLowerCase().includes(search.toLowerCase()),
      ),
    [q.data, status, search],
  );

  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      <PageHeader
        title="Requirements Traceability Matrix"
        subtitle="One row per acceptance criterion: source → criterion → HVE task → code → tests → latest result."
        actions={
          <>
            <input type="search" placeholder="Filter…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Filter rows"
              className="w-44 field" />
            <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"
              className="field">
              <option value="all">All</option><option value="red">Red</option><option value="amber">Amber</option><option value="green">Green</option>
            </select>
            {projectId && <a className="btn-ghost" href={api.rtmCsvUrl(projectId)} download><DownloadSimple size={16} aria-hidden /> CSV</a>}
          </>
        }
      />
      <div className="card overflow-auto" style={{ maxHeight: "calc(100vh - 210px)" }} tabIndex={0} role="region" aria-label="Scrollable table">
        <table className="table-base">
          <thead>
            <tr>
              <th>Status</th><th>Requirement</th><th>Criterion</th><th>HVE task</th><th>Code evidence</th>
              <th>Tests</th><th>Result</th><th>Links</th><th>Why</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.requirement_id}-${r.criterion_id}`} className="hover:bg-muted">
                <td><StatusBadge status={r.assurance_status} /></td>
                <td className="min-w-48">
                  <Link to={`/requirements/${r.requirement_id}`} className="font-mono text-xs font-semibold text-secondary hover:underline">
                    {r.requirement_id}
                  </Link>
                  <div className="mt-0.5 line-clamp-2 text-xs text-muted-foreground" title={r.requirement}>{r.requirement}</div>
                </td>
                <td className="min-w-56">
                  <span className="font-mono text-xs">{r.criterion_id}</span>
                  {r.criterion_origin === "generated" && <span className="ml-1 text-[11px] font-semibold text-violet-700 dark:text-violet-300">AI</span>}
                  <div className="text-xs">{r.criterion}</div>
                </td>
                <td className="whitespace-nowrap font-mono text-xs">{split(r.hve_tasks).map((t) => <div key={t}>{t.replace("TASK:", "")}</div>)}</td>
                <td className="font-mono text-[11px]">{split(r.code_evidence).map((c) => <div key={c}>{c}</div>)}</td>
                <td className="font-mono text-[11px]">{split(r.test_cases).map((t) => <div key={t}>{t}</div>)}</td>
                <td className="whitespace-nowrap text-xs">{r.latest_result === "no test" ? <span className="text-red-700 dark:text-red-400">no test</span> : <Outcome outcome={r.latest_result} />}</td>
                <td>{r.link_status !== "-" && <LinkBadge status={r.link_status} />}</td>
                <td className="min-w-64 text-[11px] text-muted-foreground">
                  {r.reasons.split(" | ").filter(Boolean).map((x) => (
                    <div key={x} className={x.startsWith("RED") ? "text-red-700 dark:text-red-400" : ""}>{x.replace(/^(RED|AMBER): /, "· ")}</div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-muted-foreground">{rows.length} of {q.data?.length ?? 0} rows</p>
    </QueryState>
  );
}
