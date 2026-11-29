import { Download, Gauge, Infinity as InfinityIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Progress, ProgressLabel, ProgressValue } from "@/components/ui/progress";
import { openDownload } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatUserDateTime } from "@/lib/date-time";

type AccountUsage = components["schemas"]["AccountUsage"];

export function AccountUsageCard({
  usage,
  isAdmin,
}: {
  usage: AccountUsage;
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  const quota = usage.quota;
  const costs = usage.costs;
  const unlimited = isAdmin || quota?.recurringAllowanceMicros == null;
  const percent = unlimited || !quota?.recurringAllowanceMicros
    ? 0
    : Math.min(100, (quota.spendMicros / quota.recurringAllowanceMicros) * 100);
  const money = (micros: number | null | undefined) =>
    micros == null
      ? t("billing.unlimitedLabel")
      : new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" }).format(
          micros / 1_000_000,
        );
  const quotaStatus = quota?.enforcementStatus;
  const quotaStatusLabels: Record<string, string> = {
    ACTIVE: t("billing.usageStatus.active"),
    EXHAUSTED: t("billing.usageStatus.exhausted"),
    OVERAGE: t("billing.usageStatus.overage"),
    SHADOW: t("billing.usageStatus.shadow"),
  };

  return (
    <Card className="h-full">
      <CardHeader className="border-b">
        <div className="flex items-start gap-3">
          <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted text-foreground">
            <Gauge aria-hidden="true" />
          </div>
          <div className="flex flex-col gap-1">
            <CardTitle>
              <h3>Shared-cost allowance</h3>
            </CardTitle>
            <CardDescription>
              When you use the app's API key, it spends your plan allowance first, then your top-up credits.
            </CardDescription>
          </div>
        </div>
        <CardAction>
          <Badge variant={unlimited ? "default" : "outline"}>
            {isAdmin ? "Quota exempt" : quotaStatus
              ? quotaStatusLabels[quotaStatus] ?? quotaStatus
              : "Unavailable"}
          </Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {quota?.subscriptionStatus ? (
          <div className="rounded-lg border p-3 text-sm">
            <p className="font-medium">{quota.tierName} · {t(`subscription.status.${quota.subscriptionStatus}`)}</p>
            {quota.subscriptionExpiresAt ? <p className="text-muted-foreground">{t("subscription.termEnd", { date: formatUserDateTime(quota.subscriptionExpiresAt) })}</p> : null}
          </div>
        ) : null}
        {unlimited ? (
          <Alert>
            <InfinityIcon aria-hidden="true" />
            <AlertTitle>No usage ceiling</AlertTitle>
            <AlertDescription>
              {t("billing.noCeilingDescription")}
            </AlertDescription>
          </Alert>
        ) : (
          <Progress value={percent}>
            <ProgressLabel>Recurring shared-key allowance</ProgressLabel>
            <ProgressValue>
              {() =>
                `${money(quota?.spendMicros)} / ${money(quota?.recurringAllowanceMicros)}`
              }
            </ProgressValue>
          </Progress>
        )}
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="rounded-lg bg-muted/55 p-4">
            <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              {isAdmin ? "Shared-key spend" : "Remaining balance"}
            </dt>
            <dd className="mt-1 text-xl font-semibold tabular-nums">
              {isAdmin ? money(costs?.sharedQuotaCostMicros ?? 0) : money(quota?.remainingMicros)}
            </dd>
          </div>
          <div className="rounded-lg bg-muted/55 p-4">
            <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              {isAdmin ? "BYOK estimated spend" : "Durable credits"}
            </dt>
            <dd className="mt-1 text-xl font-semibold tabular-nums">
              {isAdmin ? money(costs?.byokEstimatedCostMicros ?? 0) : money(quota?.creditBalanceMicros)}
            </dd>
          </div>
          <div className="rounded-lg bg-muted/55 p-4">
            <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Shared tokens
            </dt>
            <dd className="mt-1 text-xl font-semibold tabular-nums">
              {(usage.sharedTokens?.totalTokens ?? 0).toLocaleString()}
            </dd>
          </div>
          <div className="rounded-lg bg-muted/55 p-4">
            <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              BYOK tokens
            </dt>
            <dd className="mt-1 text-xl font-semibold tabular-nums">
              {(usage.byokTokens?.totalTokens ?? 0).toLocaleString()}
            </dd>
          </div>
        </dl>
        {quota ? (
          <p className={`text-xs ${quota.overageMicros > 0 ? "font-medium text-warning" : "text-muted-foreground"}`}>
            {quota.overageMicros > 0 ? `${money(quota.overageMicros)} overage · ` : ""}
            Resets {formatUserDateTime(quota.nextResetAt)}.
          </p>
        ) : null}
      </CardContent>
      <CardFooter className="justify-between gap-3">
        <p className="text-xs text-muted-foreground">
          If you use your own API key, this page shows an estimate. It uses none of your app allowance.
        </p>
        <a
          href="/api/account/export"
          className={buttonVariants({ variant: "outline", size: "sm" })}
          onClick={(event) => {
            event.preventDefault();
            void openDownload(event.currentTarget.href);
          }}
        >
          <Download data-icon="inline-start" />
          Export
        </a>
      </CardFooter>
    </Card>
  );
}
