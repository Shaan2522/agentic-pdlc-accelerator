import { CheckCircle, XCircle } from "@phosphor-icons/react";
import { Background, Controls, MarkerType, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import type { Graph, GraphEdge, GraphNode } from "../api/client";

/** Layered layout: provenance on the left, verification evidence on the top half,
 *  implementation evidence on the bottom half. */
const COLUMN: Record<string, number> = {
  Source: 0, ReviewFinding: 0, Requirement: 1, AcceptanceCriterion: 2, HVETask: 2,
  TestCase: 3, PlanStep: 3, TestExecution: 4, CodeArtifact: 4,
};
const BAND: Record<string, number> = {
  Source: 0, Requirement: 0, AcceptanceCriterion: 0, TestCase: 0, TestExecution: 0,
  ReviewFinding: 1, HVETask: 1, PlanStep: 1, CodeArtifact: 1,
};
const LABEL_STYLE: Record<string, { bg: string; border: string; tag: string }> = {
  Source: { bg: "#f1f5f9", border: "#94a3b8", tag: "SOURCE" },
  Requirement: { bg: "#dbeafe", border: "#2563eb", tag: "REQUIREMENT" },
  AcceptanceCriterion: { bg: "#e0f2fe", border: "#0284c7", tag: "CRITERION" },
  TestCase: { bg: "#ecfdf5", border: "#059669", tag: "TEST" },
  TestExecution: { bg: "#f0fdf4", border: "#16a34a", tag: "RESULT" },
  HVETask: { bg: "#fef3c7", border: "#d97706", tag: "HVE TASK" },
  PlanStep: { bg: "#fffbeb", border: "#f59e0b", tag: "PLAN STEP" },
  CodeArtifact: { bg: "#f5f3ff", border: "#7c3aed", tag: "CODE" },
  ReviewFinding: { bg: "#fef2f2", border: "#dc2626", tag: "REVIEW" },
};
const EDGE_COLOR: Record<string, string> = {
  verified: "#059669", confirmed: "#0284c7", proposed: "#7c3aed", stale: "#ea580c", rejected: "#94a3b8",
};
const X_GAP = 250, Y_GAP = 74, BAND_GAP = 60, WIDTH = 210;

function layout(nodes: GraphNode[]): Node[] {
  const bandHeights = [0, 0];
  const byCol = new Map<string, GraphNode[]>();
  for (const n of nodes) {
    const k = `${BAND[n.label] ?? 1}:${COLUMN[n.label] ?? 5}`;
    byCol.set(k, [...(byCol.get(k) ?? []), n]);
  }
  for (const [k, list] of byCol) bandHeights[Number(k[0])] = Math.max(bandHeights[Number(k[0])], list.length);
  const out: Node[] = [];
  for (const [k, list] of byCol) {
    const [band, col] = k.split(":").map(Number);
    const yOffset = band === 0 ? 0 : bandHeights[0] * Y_GAP + BAND_GAP;
    list.sort((a, b) => a.title.localeCompare(b.title)).forEach((n, i) => {
      const st = LABEL_STYLE[n.label] ?? { bg: "#fff", border: "#64748b", tag: n.label };
      const failed = n.label === "TestExecution" && (n.status === "failed" || n.status === "error");
      out.push({
        id: n.id,
        position: { x: col * X_GAP, y: yOffset + i * Y_GAP },
        data: {
          label: (
            <div className="text-left leading-tight" title={n.subtitle ?? undefined}>
              <div className="text-[9px] font-bold tracking-wider text-slate-600">{st.tag}</div>
              <div className="truncate text-[12px] font-semibold">{n.label === "TestExecution" ? (failed ? <><XCircle size={12} weight="fill" aria-hidden className="mr-0.5 inline align-[-1px]" />{n.title}</> : <><CheckCircle size={12} weight="fill" aria-hidden className="mr-0.5 inline align-[-1px]" />{n.title}</>) : n.title}</div>
              {n.subtitle && <div className="truncate text-[10px] text-slate-600">{n.subtitle}</div>}
            </div>
          ),
        },
        style: {
          width: WIDTH, padding: "6px 8px", borderRadius: 8, background: failed ? "#fee2e2" : st.bg,
          border: `${n.is_focus ? 3 : 1.5}px solid ${failed ? "#dc2626" : st.border}`, color: "#0f172a",
        },
        draggable: true,
      });
    });
  }
  return out;
}

function edges(list: GraphEdge[]): Edge[] {
  return list.map((e) => {
    const color = EDGE_COLOR[e.status ?? ""] ?? "#64748b";
    return {
      id: e.id, source: e.source, target: e.target,
      label: e.status === "proposed" ? `${e.rel_type} · proposed` : e.rel_type,
      labelStyle: { fontSize: 9, fill: color },
      labelBgStyle: { fillOpacity: 0.85 },
      style: { stroke: color, strokeWidth: e.status === "verified" ? 1.6 : 1.3, strokeDasharray: e.status === "proposed" ? "5 4" : undefined },
      markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
    };
  });
}

export default function TraceGraph({ graph, height = 560 }: { graph: Graph; height?: number }) {
  const navigate = useNavigate();
  const rfNodes = useMemo(() => layout(graph.nodes), [graph.nodes]);
  const rfEdges = useMemo(() => edges(graph.edges), [graph.edges]);
  return (
    <div className="card overflow-hidden" style={{ height }}>
      <ReactFlow
        nodes={rfNodes} edges={rfEdges} fitView nodesConnectable={false} proOptions={{ hideAttribution: true }}
        onNodeClick={(_, node) => {
          const n = graph.nodes.find((x) => x.id === node.id);
          if (n?.label === "Requirement") navigate(`/requirements/${n.title.split(" ")[0]}`);
        }}
      >
        <Background gap={20} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}

export function GraphLegend() {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-300">
      {Object.entries(EDGE_COLOR).map(([s, c]) => (
        <span key={s} className="inline-flex items-center gap-1.5">
          <svg width="26" height="6" aria-hidden><line x1="0" y1="3" x2="26" y2="3" stroke={c} strokeWidth="2" strokeDasharray={s === "proposed" ? "5 4" : undefined} /></svg>
          {s}
        </span>
      ))}
    </div>
  );
}
