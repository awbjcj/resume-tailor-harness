import { ArrowUpRight, FileCheck2, FileDown, Inbox, ListChecks, PenLine, Send } from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

import type { DashboardSummary } from "./use-dashboard-summary";

export const QUEUE_CARDS = [
  { key: "triage", to: "/triage", icon: Inbox, tone: "text-info" },
  { key: "approve", to: "/shortlist", icon: ListChecks, tone: "text-success" },
  { key: "tailor", to: "/pipeline?stage=approved", icon: PenLine, tone: "text-(--stage-tailored)" },
  { key: "apply", to: "/pipeline?stage=rendered", icon: Send, tone: "text-primary" },
  { key: "review", to: "/pipeline?stage=tailored", icon: FileCheck2, tone: "text-warning" },
  { key: "render", to: "/pipeline?stage=tailored", icon: FileDown, tone: "text-(--stage-rendered)" },
] as const;

export function ActionQueue({ summary }: { summary: DashboardSummary }) {
  const { t } = useTranslation();
  return (
    <div className="grid grid-cols-1 gap-3 @min-[17rem]/dashboard:grid-cols-2 @lg/dashboard:grid-cols-3 @min-[54rem]/dashboard:grid-cols-6">
      {QUEUE_CARDS.map(({ key, to, icon: Icon, tone }) => {
        const count = summary.queues[key] ?? 0;
        const empty = count === 0;
        return (
          <Link
            key={key}
            to={summary.queueTargets?.[key]?.href ?? to}
            aria-label={t(`dashboard.queueActions.${key}`, { count })}
            data-empty={empty}
            className={cn(
              "group flex min-w-0 flex-col justify-between gap-2 rounded-xl border p-3 transition-[background-color,border-color,box-shadow] duration-150 @5xl/dashboard:gap-3 @5xl/dashboard:p-4",
              "hover:border-primary/50 hover:bg-card hover:shadow-card-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
              empty ? "bg-muted/50 text-muted-foreground" : "bg-card shadow-card",
            )}
          >
            <span className="flex flex-wrap items-center justify-between gap-1">
              <span className={cn("grid size-8 place-items-center rounded-lg bg-current/10", !empty && tone)}>
                <Icon className="size-[1.125rem]" aria-hidden="true" />
              </span>
              <span className="wrap-anywhere text-2xl leading-tight font-semibold tracking-tight tabular-nums @5xl/dashboard:text-3xl">
                {count}
              </span>
            </span>
            <span className="flex items-center justify-between gap-1 text-sm font-semibold wrap-anywhere">
              {t(`dashboard.queue.${key}`)}
              <ArrowUpRight aria-hidden="true" className="size-4 shrink-0 text-muted-foreground group-hover:text-primary motion-safe:transition-transform motion-safe:group-hover:translate-x-0.5 motion-safe:group-hover:-translate-y-0.5" />
            </span>
          </Link>
        );
      })}
    </div>
  );
}
