import { useState } from "react";
import { CirclePlay } from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

import { timeAgo } from "./time-ago";
import type { DashboardSummary } from "./use-dashboard-summary";

function SessionLink({ label, progress, to, action }: {
  label: string;
  progress: string;
  to: string;
  action: string;
}) {
  const { t } = useTranslation();
  return (
    <li className="flex flex-wrap items-center gap-x-3">
      <div className="flex min-w-0 flex-1 basis-36 flex-col gap-0.5">
        <span className="wrap-anywhere text-sm font-medium">{label}</span>
        <span className="text-xs text-muted-foreground">{progress}</span>
      </div>
      <Link aria-label={action} className="inline-flex min-h-11 items-center text-sm font-medium text-primary hover:underline" to={to}>
        {t("dashboard.resume")}
      </Link>
    </li>
  );
}

export function InProgressCard({ summary }: { summary: DashboardSummary }) {
  const { t, i18n } = useTranslation();
  const [now] = useState(Date.now);
  const interviews = summary.activeInterviews ?? [];
  const coach = summary.activeCoachSession;
  if (!interviews.length && !coach) return null;
  return (
    <Card className="gap-2">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <CirclePlay className="size-[1.125rem] text-primary" aria-hidden="true" />
          <h2>{t("dashboard.inProgress")}</h2>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col gap-3">
          {interviews.map((row) => {
            const label = [row.company, row.title].filter(Boolean).join(" · ") || t("dashboard.mockInterview");
            return (
              <SessionLink
                key={row.sessionId}
                label={label}
                progress={t("dashboard.interviewProgress", {
                  asked: row.askedCount,
                  total: row.questionCount,
                  started: timeAgo(Date.parse(row.startedAt), now, i18n.resolvedLanguage),
                })}
                to={`/interview?session=${encodeURIComponent(row.sessionId)}`}
                action={t("dashboard.resumeItem", { label })}
              />
            );
          })}
          {coach && (
            <SessionLink
              label={t("dashboard.coachingInProgress")}
              progress={t(coach.savedNoteCount === 1 ? "dashboard.coachingProgress_one" : "dashboard.coachingProgress_other", {
                count: coach.savedNoteCount,
                started: timeAgo(Date.parse(coach.startedAt), now, i18n.resolvedLanguage),
              })}
              to="/coach"
              action={t("dashboard.resumeCoaching")}
            />
          )}
        </ul>
      </CardContent>
    </Card>
  );
}
