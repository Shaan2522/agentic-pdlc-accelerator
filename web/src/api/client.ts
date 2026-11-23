// Typed API client. Types are generated from the FastAPI OpenAPI schema:
//   hve-assurance openapi && npm run gen:api
import type { components } from "./schema";

type S = components["schemas"];
export type Health = S["Health"];
export type Project = S["ProjectOut"];
export type Run = S["RunOut"];
export type Dashboard = S["Dashboard"];
export type RequirementItem = S["RequirementListItem"];
export type RequirementDetail = S["RequirementDetail"];
export type CriterionDetail = S["CriterionDetail"];
export type TaskDetail = S["TaskDetail"];
export type LinkInfo = S["LinkInfo"];
export type RTMRow = S["RTMRowOut"];
export type Graph = S["GraphOut"];
export type GraphNode = S["GraphNode"];
export type GraphEdge = S["GraphEdge"];
export type Link = S["LinkOut"];
export type LinkDecision = S["LinkDecision"];
export type Finding = S["FindingOut"];
export type Audit = S["AuditOut"];
export type Coverage = S["CoverageOut"];
export type RequirementCoverage = S["RequirementCoverageOut"];
export type Quality = S["QualityOut"];
export type Consistency = S["ConsistencyOut"];
export type Approval = S["ApprovalOut"];
export type ApprovalIn = S["ApprovalIn"];
export type AvailableChangeRequest = S["AvailableChangeRequest"];
export type ChangeRequest = S["ChangeRequestOut"];
export type ChangeRequestDetail = S["ChangeRequestDetail"];
export type ImpactItem = S["ImpactItemOut"];
export type ImpactDecision = S["ImpactDecision"];
export type RequirementEdit = S["RequirementEdit"];
export type FindingDecision = S["FindingDecision"];
export type AgentRun = S["AgentRunOut"];
export type AgentRunDetail = S["AgentRunDetail"];
export type AgentStep = S["AgentStepOut"];
export type AgentProposal = S["AgentProposalOut"];
export type ProposalDecision = S["ProposalDecision"];
export type Handoff = S["HandoffOut"];
export type ClosureCheck = S["ClosureCheckOut"];
export type EvaluationDataset = S["EvaluationDatasetOut"];
export type EvaluationResult = S["EvaluationResultOut"];

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

const p = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}`;

export const api = {
  health: () => request<Health>("/api/health"),
  projects: () => request<Project[]>("/api/projects"),
  ingest: (projectId: string, provider?: string) =>
    request<Run>(`${p(projectId)}/runs`, { method: "POST", body: JSON.stringify(provider ? { provider } : {}) }),
  runs: (projectId: string) => request<Run[]>(`${p(projectId)}/runs`),
  dashboard: (projectId: string) => request<Dashboard>(`${p(projectId)}/dashboard`),
  requirements: (projectId: string) => request<RequirementItem[]>(`${p(projectId)}/requirements`),
  requirement: (projectId: string, rid: string) =>
    request<RequirementDetail>(`${p(projectId)}/requirements/${encodeURIComponent(rid)}`),
  rtm: (projectId: string) => request<RTMRow[]>(`${p(projectId)}/rtm`),
  rtmCsvUrl: (projectId: string) => `${p(projectId)}/rtm.csv`,
  graph: (projectId: string, focus?: string, hops = 2) => {
    const q = new URLSearchParams({ hops: String(hops) });
    if (focus) q.set("focus", focus);
    return request<Graph>(`${p(projectId)}/graph?${q}`);
  },
  links: (projectId: string, params: { status?: string; rel_type?: string; reviewable?: boolean } = {}) => {
    const q = new URLSearchParams();
    if (params.status) q.set("status", params.status);
    if (params.rel_type) q.set("rel_type", params.rel_type);
    if (params.reviewable) q.set("reviewable", "true");
    return request<Link[]>(`${p(projectId)}/links?${q}`);
  },
  decideLink: (projectId: string, linkId: number, body: LinkDecision) =>
    request<Link>(`${p(projectId)}/links/${linkId}`, { method: "PATCH", body: JSON.stringify(body) }),
  findings: (projectId: string) => request<Finding[]>(`${p(projectId)}/findings`),
  audit: (projectId: string) => request<Audit[]>(`${p(projectId)}/audit`),
  agentRuns: (projectId: string) => request<AgentRun[]>(`${p(projectId)}/agent-runs`),
  agentRun: (projectId: string, id: string) => request<AgentRunDetail>(`${p(projectId)}/agent-runs/${encodeURIComponent(id)}`),
  agentProposals: (projectId: string, kind?: string) =>
    request<AgentProposal[]>(`${p(projectId)}/agent-proposals${kind ? `?kind=${encodeURIComponent(kind)}` : ""}`),
  decideProposal: (projectId: string, id: number, body: ProposalDecision) =>
    request<AgentProposal>(`${p(projectId)}/agent-proposals/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  draftUrl: (projectId: string, id: number) => `${p(projectId)}/agent-proposals/${id}/draft.py`,
  coverage: (projectId: string) => request<Coverage>(`${p(projectId)}/coverage`),
  quality: (projectId: string) => request<Quality[]>(`${p(projectId)}/quality`),
  consistency: (projectId: string) => request<Consistency>(`${p(projectId)}/consistency`),
  approve: (projectId: string, rid: string, body: ApprovalIn) =>
    request<Approval>(`${p(projectId)}/requirements/${encodeURIComponent(rid)}/approvals`, { method: "POST", body: JSON.stringify(body) }),
  approvals: (projectId: string) => request<Approval[]>(`${p(projectId)}/approvals`),
  editRequirement: (projectId: string, rid: string, body: RequirementEdit) =>
    request<ChangeRequestDetail>(`${p(projectId)}/requirements/${encodeURIComponent(rid)}/edits`, { method: "POST", body: JSON.stringify(body) }),
  decideFinding: (projectId: string, id: number, body: FindingDecision) =>
    request<Finding>(`${p(projectId)}/findings/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  availableChangeRequests: (projectId: string) => request<AvailableChangeRequest[]>(`${p(projectId)}/change-requests/available`),
  changeRequests: (projectId: string) => request<ChangeRequest[]>(`${p(projectId)}/change-requests`),
  applyChangeRequest: (projectId: string, path: string, actor: string, provider?: string) =>
    request<ChangeRequestDetail>(`${p(projectId)}/change-requests`, { method: "POST", body: JSON.stringify({ path, actor, provider }) }),
  changeRequest: (projectId: string, crId: string) => request<ChangeRequestDetail>(`${p(projectId)}/change-requests/${encodeURIComponent(crId)}`),
  decideImpact: (projectId: string, crId: string, itemId: number, body: ImpactDecision) =>
    request<ImpactItem>(`${p(projectId)}/change-requests/${encodeURIComponent(crId)}/impact/${itemId}`, { method: "PATCH", body: JSON.stringify(body) }),
  handoffs: (projectId: string) => request<Handoff[]>(`${p(projectId)}/handoffs`),
  handoff: (projectId: string, crId: string) =>
    request<Handoff | null>(`${p(projectId)}/change-requests/${encodeURIComponent(crId)}/handoff`),
  handOff: (projectId: string, crId: string, actor: string) =>
    request<Handoff>(`${p(projectId)}/change-requests/${encodeURIComponent(crId)}/handoff`, { method: "POST", body: JSON.stringify({ actor }) }),
  closureCheck: (projectId: string, crId: string, actor: string) =>
    request<Handoff>(`${p(projectId)}/change-requests/${encodeURIComponent(crId)}/handoff/check`, { method: "POST", body: JSON.stringify({ actor }) }),
  evaluation: () => request<EvaluationDataset[]>(`/api/evaluation`),
  runEvaluation: (dataset: string) =>
    request<EvaluationDataset>(`/api/evaluation/runs`, { method: "POST", body: JSON.stringify({ dataset }) }),
  packageUrl: (projectId: string, crId: string, fmt: "json" | "md") =>
    `${p(projectId)}/change-requests/${encodeURIComponent(crId)}/package${fmt === "md" ? ".md" : ""}`,
};
