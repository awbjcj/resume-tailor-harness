import { ChartNoAxesColumn } from "lucide-react";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

import type { DashboardSummary } from "./use-dashboard-summary";

const status = (key: string) => (summary: DashboardSummary) => summary.statusCounts[key] ?? 0;

export const RAIL_STAGES = [
  { key: "raw", count: (s: DashboardSummary) => (s.statusCounts.raw ?? 0) + (s.statusCounts.extracted ?? 0) },
  { key: "triage", count: status("filtered") },
  { key: "shortlist", count: status("shortlisted") },
  { key: "approved", count: status("approved") },
  { key: "tailored", count: status("tailored") },
  { key: "rendered", count: status("rendered") },
  { key: "applied", count: (s: DashboardSummary) => s.applied },
] as const;

export function StageRail({ summary }: { summary: DashboardSummary }) {
  const { t } = useTranslation();
  const stages = RAIL_STAGES.map((stage) => ({ key: stage.key, count: stage.count(summary) }));
  // Stage counts are independent snapshots, not a cumulative conversion rate.
  const maximum = Math.max(1, ...stages.map((stage) => stage.count));
  return (
    <section aria-labelledby="pipeline-stages" className="@container/stages rounded-xl bg-card p-4 shadow-card ring-1 ring-border @xl/dashboard:p-5">
      <h2 id="pipeline-stages" className="mb-4 flex items-center gap-2 text-base font-semibold tracking-tight">
        <ChartNoAxesColumn className="size-[1.125rem] text-primary" aria-hidden="true" />
        {t("dashboard.pipelineStages")}
      </h2>
      <ol
        className="grid gap-2.5 @2xl/stages:grid-cols-7 @2xl/stages:gap-4 @4xl/stages:gap-6"
      >
        {stages.map(({ key, count }) => (
          <li
            key={key}
            className="grid min-w-0 grid-cols-[5.5rem_1fr_3rem] items-center gap-2 @max-[14rem]/stages:grid-cols-[minmax(0,1fr)_auto] @2xl/stages:flex @2xl/stages:flex-col @2xl/stages:items-start @2xl/stages:gap-1"
          >
            <span className={cn("col-start-3 row-start-1 text-end text-sm font-semibold tracking-tight tabular-nums @max-[14rem]/stages:col-start-2 @2xl/stages:text-2xl", !count && "text-muted-foreground")}>
              {count}
            </span>
            <span className="col-start-1 row-start-1 text-sm font-medium text-muted-foreground @2xl/stages:order-first">
              {t(`dashboard.stages.${key}`)}
            </span>
            <span aria-hidden="true" className="col-start-2 row-start-1 h-1.5 w-full overflow-hidden rounded-full bg-muted @max-[14rem]/stages:col-span-full @max-[14rem]/stages:row-start-2 @2xl/stages:mt-1.5">
              <span className="block h-full rounded-full bg-primary" style={{ width: `${(count / maximum) * 100}%` }} />
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
