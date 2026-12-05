import { cn } from "@/lib/utils";
import { useTranslation } from "react-i18next";

import type { DashboardSummary } from "./use-dashboard-summary";

type Stage = {
  key: string;
  label: string;
  labelKey: `dashboard.stages.${"raw" | "triage" | "shortlist" | "approved" | "tailored" | "rendered" | "applied"}`;
  count: (s: DashboardSummary) => number;
};

const status = (key: string) => (s: DashboardSummary) =>
  s.statusCounts[key] ?? 0;

export const RAIL_STAGES: Stage[] = [
  {
    key: "raw",
    label: "Raw",
    labelKey: "dashboard.stages.raw",
    count: (s) => (s.statusCounts.raw ?? 0) + (s.statusCounts.extracted ?? 0),
  },
  { key: "triage", label: "Triage", labelKey: "dashboard.stages.triage", count: status("filtered") },
  { key: "shortlist", label: "Shortlist", labelKey: "dashboard.stages.shortlist", count: status("shortlisted") },
  { key: "approved", label: "Approved", labelKey: "dashboard.stages.approved", count: status("approved") },
  { key: "tailored", label: "Tailored", labelKey: "dashboard.stages.tailored", count: status("tailored") },
  { key: "rendered", label: "Rendered", labelKey: "dashboard.stages.rendered", count: status("rendered") },
  { key: "applied", label: "Applied", labelKey: "dashboard.stages.applied", count: (s) => s.applied },
];

export function StageRail({ summary }: { summary: DashboardSummary }) {
  const { t } = useTranslation();
  return (
    <ol
      aria-label={t("dashboard.pipelineStages")}
      className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,6rem),1fr))] gap-x-3 gap-y-4 rounded-lg border bg-card p-4 shadow-card"
    >
      {RAIL_STAGES.map((stage) => {
        const count = stage.count(summary);
        const empty = count === 0;
        return (
          <li key={stage.key} className="min-w-0 border-s-2 border-border ps-3">
            <div
              className={cn(
                "text-2xl font-semibold tabular-nums leading-none tracking-[-0.02em]",
                // Only the count recedes when a stage is empty; the label is
                // wayfinding and has to stay readable at every state.
                empty && "text-muted-foreground",
              )}
            >
              {count}
            </div>
            <div className="mt-1 text-xs leading-snug font-medium text-muted-foreground">
              {t(stage.labelKey)}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
