import { useMemo } from "react";
import "@/i18n/workflow";
import { useTranslation } from "react-i18next";

import { useDashboardSummary, type DashboardSummary } from "@/features/dashboard/use-dashboard-summary";
import { useSetupStatus, type SetupStatus } from "@/features/settings/use-setup-status";

/** Derive the journey rail from the setup status and dashboard summary. */
export type JourneyStageId = "profile" | "sources" | "pull" | "shortlist" | "tailor";
export type JourneyStageState = "done" | "current" | "upcoming";

/** How a stage's call-to-action is fulfilled. `pull` opens the Pull dialog
 *  (reusing the real launcher); everything else navigates to a route. */
export type JourneyCta =
  | { readonly label: string; readonly to: string }
  | { readonly label: string; readonly pull: true };

interface JourneyStageDef {
  readonly id: JourneyStageId;
  /** Short noun for the rail node (e.g. "Profile"). */
  readonly label: string;
  /** One line of what to do at this step, shown when it is the current step. */
  readonly hint: string;
  readonly cta: JourneyCta;
  readonly done: (s: SetupStatus, d: DashboardSummary) => boolean;
  /** Optional count shown on the current rail node. */
  readonly count?: (s: SetupStatus, d: DashboardSummary) => number;
}

export interface JourneyStage {
  readonly id: JourneyStageId;
  readonly label: string;
  readonly hint: string;
  readonly cta: JourneyCta;
  readonly state: JourneyStageState;
  readonly count: number | null;
  readonly actionKind?: "tailor" | "review" | "render" | "apply";
}

export interface Journey {
  readonly stages: readonly JourneyStage[];
  /** First stage not yet done, or null once every stage is complete. */
  readonly currentStep: JourneyStageId | null;
  readonly complete: boolean;
}

/** Jobs that actually entered the funnel — rejected never appears on the
 *  rail/queues, so it must not count as "the funnel has jobs in it". */
function activeJobCount(d: DashboardSummary): number {
  return Object.entries(d.statusCounts).reduce(
    (sum, [status, count]) => (status === "rejected" ? sum : sum + count),
    0,
  );
}

const status = (d: DashboardSummary, key: string): number => d.statusCounts[key] ?? 0;

const pastShortlist = (d: DashboardSummary): number =>
  status(d, "shortlisted") + status(d, "approved") + status(d, "tailored") + status(d, "rendered");

const JOURNEY_STAGES: readonly JourneyStageDef[] = [
  {
    id: "profile",
    label: "Profile",
    hint: "Add your resume and build your profile so tailoring has facts to draw on.",
    cta: { label: "Build your profile", to: "/profile" },
    done: (s) => (s.profile.hasResume || s.profile.canRebuild) && Boolean(s.profile.factsBuiltAt) && s.profile.freshness !== "refresh-needed",
    count: (s) => s.profile.documentCount,
  },
  {
    id: "sources",
    label: "Sources",
    hint: "Set a search and enable at least one source so the agent knows where to look.",
    cta: { label: "Add sources", to: "/settings/sources" },
    done: (s, d) => (s.search.configured && s.sources.enabledCount > 0) || activeJobCount(d) > 0,
    count: (s) => s.sources.enabledCount,
  },
  {
    id: "pull",
    label: "Pull",
    hint: "Pull your first jobs to start reviewing new postings.",
    cta: { label: "Pull jobs", pull: true },
    done: (_s, d) => activeJobCount(d) > 0,
    count: (_s, d) => activeJobCount(d),
  },
  {
    id: "shortlist",
    label: "Shortlist",
    hint: "Review high-fit jobs and approve the ones worth tailoring.",
    cta: { label: "Review shortlist", to: "/shortlist" },
    done: (_s, d) => pastShortlist(d) > 0,
    count: (_s, d) => d.queues.approve ?? 0,
  },
  {
    id: "tailor",
    label: "Application",
    hint: "Tailor, review, and render your resume, then prepare your application and record it after submission is confirmed.",
    cta: { label: "Tailor a resume", to: "/pipeline?stage=approved" },
    done: (_s, d) => d.applied > 0,
    count: (_s, d) => ["tailor", "review", "render", "apply"].reduce((sum, key) => sum + (d.queues[key] ?? 0), 0),
  },
];

const JOURNEY_COPY = {
  profile: {
    label: "journey.stages.profile.label",
    hint: "journey.stages.profile.hint",
    cta: "journey.stages.profile.cta",
  },
  sources: {
    label: "journey.stages.sources.label",
    hint: "journey.stages.sources.hint",
    cta: "journey.stages.sources.cta",
  },
  pull: {
    label: "journey.stages.pull.label",
    hint: "journey.stages.pull.hint",
    cta: "journey.stages.pull.cta",
  },
  shortlist: {
    label: "journey.stages.shortlist.label",
    hint: "journey.stages.shortlist.hint",
    cta: "journey.stages.shortlist.cta",
  },
  tailor: {
    label: "journey.stages.tailor.label",
    hint: "journey.stages.tailor.hint",
    cta: "journey.stages.tailor.cta",
  },
} as const;

/** Pure derivation — exported for unit tests and reused by the hook. */
export function deriveJourney(s: SetupStatus, d: DashboardSummary): Journey {
  const currentStep = JOURNEY_STAGES.find((stage) => !stage.done(s, d))?.id ?? null;
  const stages = JOURNEY_STAGES.map((stage): JourneyStage => {
    const isDone = stage.done(s, d);
    const state: JourneyStageState = isDone
      ? "done"
      : stage.id === currentStep
        ? "current"
        : "upcoming";
    return {
      id: stage.id,
      label: stage.label,
      hint: stage.hint,
      cta: stage.cta,
      state,
      count: stage.count ? stage.count(s, d) : null,
      ...(stage.id === "tailor" ? (() => {
        const kind = (["tailor", "review", "render", "apply"] as const).find((key) => d.queueTargets?.[key]);
        const target = kind ? d.queueTargets?.[kind] : undefined;
        return kind && target ? { actionKind: kind, cta: { label: stage.cta.label, to: target.href } } : {};
      })() : {}),
    };
  });
  return {
    stages,
    currentStep,
    complete: currentStep === null,
  };
}

/** React hook: returns the derived journey, or null while either query loads. */
export function useJourney(): Journey | null {
  const { t } = useTranslation();
  const setup = useSetupStatus();
  const summary = useDashboardSummary();
  const s = setup.data;
  const d = summary.data;
  return useMemo(() => {
    if (!s || !d) return null;
    const journey = deriveJourney(s, d);
    return {
      ...journey,
      stages: journey.stages.map((stage) => {
        const copy = JOURNEY_COPY[stage.id];
        const label = stage.actionKind ? t(`workflow.next.${stage.actionKind}`) : t(copy.cta);
        const cta = "pull" in stage.cta
          ? { label, pull: true as const }
          : { label, to: stage.cta.to };
        return {
          ...stage,
          label: t(copy.label),
          hint: t(copy.hint),
          cta,
        };
      }),
    };
  }, [d, s, t]);
}
