import type { ReactNode } from "react";
import { ApiError } from "../api/client";
import { IngestButton } from "./Layout";
import { ErrorBox, Loading } from "./ui";

/** Shared loading / error / "not ingested yet" handling for project-scoped queries. */
export function QueryState({ isLoading, error, children }: { isLoading: boolean; error: unknown; children: ReactNode }) {
  if (isLoading) return <Loading />;
  if (error instanceof ApiError && error.status === 409) {
    return (
      <div className="card mx-auto max-w-xl p-8 text-center">
        <h2 className="text-lg font-semibold">No assurance data yet</h2>
        <p className="mt-2 text-sm text-slate-500">
          Run the first ingestion to extract requirements from the BRD and connect HVE tasks, code, tests and test results.
        </p>
        <div className="mt-5">
          <IngestButton primary />
        </div>
      </div>
    );
  }
  if (error) return <ErrorBox error={error} />;
  return <>{children}</>;
}
