import type { QueryClient, QueryKey } from "@tanstack/react-query";
import { refreshQueries } from "@/lib/refresh-queries";

export function refreshJobViews(client: QueryClient, jobId?: number, ...extra: QueryKey[]) {
  return refreshQueries(
    client,
    jobId === undefined ? ["job"] : ["job", jobId],
    ["shortlist"], ["pipeline"], ["triage"], ["dashboard-summary"], ...extra,
  );
}

/** Manual edits, timeline events and accepted proposals all change the funnel. */
export function refreshApplicationViews(client: QueryClient, jobId?: number) {
  return refreshJobViews(
    client, jobId, ["applications"], ["analytics-timeline"],
    jobId === undefined ? ["application-events"] : ["application-events", jobId],
  );
}
