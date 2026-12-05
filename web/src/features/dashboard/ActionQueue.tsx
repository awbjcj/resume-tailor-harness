import { ArrowUpRight } from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { Card, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

import type { DashboardSummary } from "./use-dashboard-summary";

export const QUEUE_CARDS = [
  { key: "triage", verb: "Triage", verbKey: "dashboard.queue.triage", sub: "new jobs to sort", subKey: "dashboard.queue.triageDetail", to: "/triage" },
  {
    key: "approve",
    verb: "Approve",
    verbKey: "dashboard.queue.approve",
    sub: "shortlisted picks",
    subKey: "dashboard.queue.approveDetail",
    to: "/shortlist",
  },
  {
    key: "tailor",
    verb: "Tailor",
    verbKey: "dashboard.queue.tailor",
    sub: "approved and ready",
    subKey: "dashboard.queue.tailorDetail",
    to: "/pipeline?stage=approved",
  },
  {
    key: "apply",
    verb: "Apply",
    verbKey: "dashboard.queue.apply",
    sub: "rendered resumes",
    subKey: "dashboard.queue.applyDetail",
    to: "/pipeline?stage=rendered",
  },
  { key: "review", verb: "Review", verbKey: "dashboard.queue.review", sub: "resumes needing checks", subKey: "dashboard.queue.reviewDetail", to: "/pipeline?stage=tailored" },
  { key: "render", verb: "Render", verbKey: "dashboard.queue.render", sub: "PDFs to create", subKey: "dashboard.queue.renderDetail", to: "/pipeline?stage=tailored" },
] as const;

export function ActionQueue({ summary }: { summary: DashboardSummary }) {
  const { t } = useTranslation();
  return (
    <div className="grid grid-cols-2 gap-2 sm:gap-3 xl:grid-cols-3">
      {QUEUE_CARDS.map((card) => {
        const count = summary.queues[card.key] ?? 0;
        const empty = count === 0;
        return (
          <Link
            key={card.key}
            to={summary.queueTargets?.[card.key]?.href ?? card.to}
            aria-label={t(`dashboard.queueActions.${card.key}`, { count })}
            className="group rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
            data-empty={empty}
          >
            <Card
              className={cn(
                "relative h-full justify-between gap-3 p-3.5 transition-[background-color,box-shadow] duration-150 ease-out-strong sm:p-4",
                "group-hover:bg-accent group-focus-visible:bg-accent",
                !empty && "border-s-2 border-primary",
              )}
            >
              <CardTitle className="pe-5 text-sm">{t(card.verbKey)}</CardTitle>
              <ArrowUpRight aria-hidden="true" className="absolute end-3 top-3.5 size-4 text-muted-foreground motion-safe:transition-transform motion-safe:group-hover:translate-x-0.5 motion-safe:group-hover:-translate-y-0.5" />
              <span className={cn("text-3xl leading-none font-semibold tracking-tight tabular-nums", empty && "text-muted-foreground")}>
                {count}
              </span>
            </Card>
          </Link>
        );
      })}
    </div>
  );
}
