import { Link } from "react-router-dom";
import { Check } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { PullDialog } from "@/features/runs/RunLaunchDialogs";
import { cn } from "@/lib/utils";

import { useJourney, type JourneyCta, type JourneyStage } from "./use-journey";

/** Renders a stage's call-to-action: the Pull step reuses the real launcher
 *  dialog; every other step is a route link. */
function StageAction({ cta }: { cta: JourneyCta }) {
  if ("pull" in cta) return <PullDialog triggerLabel={cta.label} />;
  return (
    <Button size="sm" render={<Link to={cta.to}>{cta.label}</Link>} />
  );
}

function Node({
  stage,
  index,
  connectorDone,
}: {
  stage: JourneyStage;
  index: number;
  connectorDone: boolean;
}) {
  const { t } = useTranslation();
  const isDone = stage.state === "done";
  const isCurrent = stage.state === "current";
  return (
    <li
      aria-current={isCurrent ? "step" : undefined}
      className="relative flex min-w-0 items-center gap-3 @md/journey:flex-col @md/journey:gap-2 @md/journey:text-center"
    >
      {index > 0 && (
        <span
          aria-hidden="true"
          className={cn("absolute top-4 right-[calc(50%+1.25rem)] hidden h-px w-[calc(100%-2.5rem)] @md/journey:block", connectorDone ? "bg-primary" : "bg-border")}
        />
      )}
      <span
        aria-hidden="true"
        className={cn(
          "flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums @md/journey:size-8 @md/journey:text-sm",
          isDone && "border-accent bg-accent text-accent-foreground",
          isCurrent && "border-primary bg-primary text-primary-foreground ring-4 ring-primary/15",
          stage.state === "upcoming" && "border-input text-muted-foreground",
        )}
      >
        {isDone ? <Check className="size-4" /> : index + 1}
      </span>
      <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-2 gap-y-0.5 wrap-anywhere @md/journey:flex-col">
        <span className={cn("text-sm font-semibold @md/journey:text-xs", isCurrent ? "text-foreground" : "text-muted-foreground")}>
          {stage.label}
        </span>
        {isCurrent && stage.count != null && stage.count > 0 && (
          <span className="text-xs tabular-nums text-muted-foreground">{t("journey.waiting", { count: stage.count })}</span>
        )}
      </span>
    </li>
  );
}

export function JourneyRail() {
  const { t } = useTranslation();
  const journey = useJourney();
  if (!journey || journey.complete) return null;

  const current = journey.stages.find((s) => s.state === "current");

  return (
    <section aria-label={t("journey.label")} className="@container/journey overflow-hidden rounded-xl bg-card shadow-card ring-1 ring-border">
      <ol className="grid gap-2 p-4 @md/journey:grid-cols-5 @md/journey:items-start @md/journey:gap-0 @md/journey:p-6">
        {journey.stages.map((stage, i) => (
          <Node
            key={stage.id}
            stage={stage}
            index={i}
            connectorDone={i > 0 && journey.stages[i - 1].state === "done"}
          />
        ))}
      </ol>
      {current && (
        <div className="flex flex-col gap-3 border-t bg-accent/40 p-4 @md/journey:flex-row @md/journey:items-center @md/journey:gap-6 @md/journey:px-6 [&>[data-slot=button]]:h-auto [&>[data-slot=button]]:min-h-11 [&>[data-slot=button]]:whitespace-normal">
          <div className="min-w-0 flex-1">
            <h2 className="font-semibold text-accent-foreground">{t("journey.next")} {current.label}</h2>
            <p className="mt-1 max-w-prose text-sm leading-relaxed">{current.hint}</p>
          </div>
          <StageAction cta={current.cta} />
        </div>
      )}
    </section>
  );
}
