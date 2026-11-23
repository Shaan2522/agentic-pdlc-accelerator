import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import "./index.css";
import Dashboard from "./pages/Dashboard";
import { AuditLog, Findings } from "./pages/Findings";
import Links from "./pages/Links";
import Requirements from "./pages/Requirements";
import RTM from "./pages/RTM";
import Changes from "./pages/Changes";
import Consistency from "./pages/Consistency";
import Coverage from "./pages/Coverage";
import Quality from "./pages/Quality";
import Agents from "./pages/Agents";
import Investigation from "./pages/Investigation";
import Handoffs from "./pages/Handoffs";
import Evaluation from "./pages/Evaluation";
import { ProjectProvider } from "./project";
import { Loading } from "./components/ui";

// The graph library is large: load graph pages on demand.
const GraphPage = lazy(() => import("./pages/GraphPage"));
const RequirementDetail = lazy(() => import("./pages/RequirementDetail"));
const ChangeDetail = lazy(() => import("./pages/ChangeDetail"));

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: (count, err) => count < 1 && !(err && "status" in err), staleTime: 10_000 } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ProjectProvider>
        <BrowserRouter>
          <Suspense fallback={<Loading />}>
          <Routes>
            <Route element={<Layout />}>
              <Route index element={<Dashboard />} />
              <Route path="requirements" element={<Requirements />} />
              <Route path="requirements/:rid" element={<RequirementDetail />} />
              <Route path="rtm" element={<RTM />} />
              <Route path="graph" element={<GraphPage />} />
              <Route path="links" element={<Links />} />
              <Route path="changes" element={<Changes />} />
              <Route path="changes/:crId" element={<ChangeDetail />} />
              <Route path="handoffs" element={<Handoffs />} />
          <Route path="evaluation" element={<Evaluation />} />
              <Route path="coverage" element={<Coverage />} />
              <Route path="consistency" element={<Consistency />} />
              <Route path="quality" element={<Quality />} />
              <Route path="findings" element={<Findings />} />
              <Route path="agents" element={<Agents />} />
              <Route path="agents/:runId" element={<Agents />} />
              <Route path="investigation" element={<Investigation />} />
              <Route path="audit" element={<AuditLog />} />
              <Route path="*" element={<p className="text-sm text-slate-500">Page not found.</p>} />
            </Route>
          </Routes>
          </Suspense>
        </BrowserRouter>
      </ProjectProvider>
    </QueryClientProvider>
  </StrictMode>,
);
