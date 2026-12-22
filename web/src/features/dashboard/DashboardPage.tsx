import { CalendarDays } from "lucide-react";
import { useTranslation } from "react-i18next";
import { PageFeedback } from "@/components/QueryFeedback";
import { JourneyRail } from "@/features/journey/JourneyRail";
import { formatUserDate } from "@/lib/date-time";

import { ActionQueue } from "./ActionQueue";
import { ApplicationNotifications } from "./ApplicationNotifications";
import { AttentionCard } from "./AttentionCard";
import { DeskHealth } from "./DeskHealth";
import { InProgressCard } from "./InProgressCard";
import { InsightsCard } from "./InsightsCard";
import { RecentRuns } from "./RecentRuns";
import { QuickAccess } from "./QuickAccess";
import { StageRail } from "./StageRail";
import { UpcomingCard } from "./UpcomingCard";
import { useDashboardSummary } from "./use-dashboard-summary";

export function DashboardPage() {
  const { t, i18n } = useTranslation();
  const { data: summary, isPending, error, refetch } = useDashboardSummary();
  if (error || isPending || !summary) return <PageFeedback title={t("nav.dashboard")} error={error} onRetry={refetch} />;

  const waiting = Object.values(summary.queues).reduce((a, b) => a + b, 0);
  // rejected is terminal-negative and never appears on the rail/queues (see
  // StageRail), so it must not count toward "the funnel has jobs in it".
  const totalJobs = Object.entries(summary.statusCounts).reduce(
    (sum, [status, count]) => (status === "rejected" ? sum : sum + count),
    0,
  );
  const today = new Date();
  const date = formatUserDate(today, i18n.resolvedLanguage, {
    weekday: "long",
    month: "long",
    day: "numeric",
    year: "numeric",
  });

  return (
    <div className="@container/dashboard flex min-w-0 flex-col gap-4 wrap-anywhere @xl/shell:gap-5">
      <header className="flex flex-col gap-1.5 @2xl/dashboard:flex-row-reverse @2xl/dashboard:items-center @2xl/dashboard:justify-between @2xl/dashboard:gap-6">
        <time dateTime={today.toLocaleDateString("en-CA")} className="flex shrink-0 items-center gap-2 text-sm font-medium text-muted-foreground">
          <CalendarDays className="size-4" aria-hidden="true" />
          {date}
        </time>
        <h1 className="text-2xl font-semibold tracking-[-0.035em] text-balance @xl/dashboard:text-3xl @5xl/dashboard:text-[2rem]">
          {waiting === 0
            ? t("dashboard.waiting_zero", { count: waiting })
            : waiting === 1
              ? t("dashboard.waiting_one", { count: waiting })
              : t("dashboard.waiting_other", { count: waiting })}
        </h1>
      </header>
      {totalJobs > 0 && <ActionQueue summary={summary} />}
      <JourneyRail />
      {totalJobs > 0 && <StageRail summary={summary} />}
      <ApplicationNotifications />
      <UpcomingCard events={summary.upcomingEvents ?? []} />
      <AttentionCard />
      <aside
        aria-label={t("dashboard.systemStatus")}
        className="flex flex-wrap gap-px overflow-hidden rounded-xl bg-border shadow-card ring-1 ring-border empty:hidden [&>*]:flex-1 [&>*]:basis-64 [&>*]:rounded-none [&>*]:shadow-none [&>*]:ring-0 [&>*]:@xl/dashboard:[--card-spacing:--spacing(5)]"
      >
        <InProgressCard summary={summary} />
        <InsightsCard summary={summary} />
        <DeskHealth />
      </aside>
      <RecentRuns />
      <QuickAccess />
    </div>
  );
}
