import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { QueryFeedback } from "@/components/QueryFeedback";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "@/components/ui/table";
import { modelTierLabel } from "@/i18n/model-labels";
import { cn } from "@/lib/utils";
import type { paths } from "@/lib/api/schema";
import { ResetSectionButton } from "../ResetSectionButton";
import { SaveBar } from "../SaveBar";
import { useConfig, useSaveConfig, type ConfigPath } from "../use-config";
import { useDraft } from "../use-draft";
import { SettingsPage } from "../SettingsPage";

type ReviewDoc = paths["/api/config/review"]["get"]["responses"][200]["content"]["application/json"];
type ReviewerEntry = NonNullable<ReviewDoc["reviewers"]>[number];
type LengthBudget = ReviewDoc["lengthBudget"];
type ModelTier = ReviewDoc["tailorTier"];

const MODEL_TIERS = ["cheap", "mid", "premium"] as const;

const ROSTERS = [
  {
    id: "fast",
    label: "Fast",
    endpoint: "/api/config/review" as ConfigPath,
    description: "Used by default when tailoring a resume.",
  },
  {
    id: "deep",
    label: "Deep",
    endpoint: "/api/config/review-deep" as ConfigPath,
    description: "Used when \"Deep review\" is selected while tailoring. It has a separate saved roster.",
  },
] as const;

type RosterId = (typeof ROSTERS)[number]["id"];

/** What each shipped reviewer actually judges. The table used to be five bare
 *  names, which made weight and tier look arbitrary. */
type ReviewerNoteKey =
  | "review.reviewerNotes.factCheck"
  | "review.reviewerNotes.atsKeyword"
  | "review.reviewerNotes.recruiter"
  | "review.reviewerNotes.hiringManager"
  | "review.reviewerNotes.concision"
  | "review.reviewerNotes.mustHaveCoverage";

const REVIEWER_NOTE_KEYS: Record<string, ReviewerNoteKey> = {
  "fact-check": "review.reviewerNotes.factCheck",
  "ats-keyword": "review.reviewerNotes.atsKeyword",
  recruiter: "review.reviewerNotes.recruiter",
  "hiring-manager": "review.reviewerNotes.hiringManager",
  concision: "review.reviewerNotes.concision",
  "must-have-coverage": "review.reviewerNotes.mustHaveCoverage",
};

export function ReviewSettingsPage() {
  useTranslation();
  const [rosterId, setRosterId] = useState<RosterId>("fast");
  const [resetVersion, setResetVersion] = useState(0);
  // Switching rosters swaps `key` below, which unmounts the form and takes the
  // unsaved draft with it. Tracking the active form's dirty state up here lets
  // the switch ask first instead of silently discarding typing.
  const [dirty, setDirty] = useState(false);
  const [pendingRoster, setPendingRoster] = useState<RosterId | null>(null);
  const roster = ROSTERS.find((r) => r.id === rosterId) ?? ROSTERS[0];

  const requestRoster = (next: RosterId) => {
    if (next === rosterId) return;
    if (dirty) setPendingRoster(next);
    else setRosterId(next);
  };

  return (
    <SettingsPage title="Review panel" description="Choose how the app checks, scores, and revises your resume. Fast and Deep reviews save their settings separately." actions={<ResetSectionButton sectionId="review" label="Review panel" onReset={() => setResetVersion((version) => version + 1)} />}>

      {/* Fast/Deep is the SCOPE of this page, not a setting on it — every
          control below belongs to the selected roster. Rendering it as a
          labelled Field put it in the same visual class as "Max rounds" and
          forced a horizontal Field whose description never aligned. */}
      <div className="flex flex-col gap-1.5 border-b pb-4">
        <ToggleGroup
          aria-label="Roster"
          value={[rosterId]}
          onValueChange={(values) => {
            const next = values.at(-1) as RosterId | undefined;
            if (next) requestRoster(next);
          }}
        >
          {ROSTERS.map((r) => (
            <ToggleGroupItem key={r.id} value={r.id} aria-label={`${r.label} roster`}>
              {r.label}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        {/* Every description occupies the SAME grid cell, with the inactive
            ones kept in flow but invisible. The box is therefore always as
            tall as the longest description at the current width, so switching
            rosters cannot shift the page — and unlike a reserved min-height,
            that stays true at every viewport instead of just the one the
            number was measured at. */}
        <div className="grid text-sm leading-tight text-muted-foreground">
          {ROSTERS.map((r) => (
            <p
              key={r.id}
              aria-hidden={r.id !== rosterId}
              className={cn(
                "col-start-1 row-start-1",
                r.id !== rosterId && "invisible",
              )}
            >
              {r.description}
            </p>
          ))}
        </div>
      </div>

      <Alert>
        <AlertDescription>
          The default weights are calibrated. Change them only when you have a clear reason.
        </AlertDescription>
      </Alert>

      <ReviewRosterForm
        key={`${roster.id}:${resetVersion}`}
        endpoint={roster.endpoint}
        onDirtyChange={setDirty}
      />

      <AlertDialog
        open={pendingRoster !== null}
        onOpenChange={(open: boolean) => {
          if (!open) setPendingRoster(null);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Discard unsaved changes?</AlertDialogTitle>
            <AlertDialogDescription>
              Your edits to the {roster.label} roster haven't been saved. Switching
              rosters will discard them.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep editing</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (pendingRoster) setRosterId(pendingRoster);
                setPendingRoster(null);
              }}
            >
              Discard and switch
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SettingsPage>
  );
}

/** A labelled whole-number input bound to one draft field. Twenty-odd of these
 *  by hand is where transcription bugs live. */
function NumberField({
  id, label, description, value, min = 0, onChange, invalid,
}: {
  id: string;
  label: string;
  description?: string;
  value: number;
  min?: number;
  onChange: (value: number) => void;
  invalid?: string;
}) {
  return (
    <Field data-invalid={invalid ? true : undefined}>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <Input
        id={id}
        type="number"
        inputMode="numeric"
        min={min}
        value={value}
        aria-invalid={invalid ? true : undefined}
        onChange={(e) => onChange(Number(e.target.value || 0))}
      />
      {description && <FieldDescription>{description}</FieldDescription>}
      {invalid && <FieldError>{invalid}</FieldError>}
    </Field>
  );
}

function TierToggle({
  label, value, onChange, nameKey,
}: {
  label: string;
  value: ModelTier;
  onChange: (tier: ModelTier) => void;
  nameKey: "model.tierNames.writer" | "model.tierNames.reviser";
}) {
  const { t } = useTranslation();
  return (
    <Field>
      <FieldLabel>{label}</FieldLabel>
      <ToggleGroup
        value={[value]}
        onValueChange={(values) => {
          const tier = values.at(-1) as ModelTier | undefined;
          if (tier) onChange(tier);
        }}
      >
        {MODEL_TIERS.map((tier) => (
          <ToggleGroupItem
            key={tier}
            value={tier}
            aria-label={t("model.tierChoice", {
              tier: modelTierLabel(t, tier),
              name: t(nameKey),
            })}
          >
            {modelTierLabel(t, tier)}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    </Field>
  );
}

function SwitchField({
  id, label, description, checked, onChange,
}: {
  id: string;
  label: string;
  description: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    // FieldContent, not a bare div: `fieldVariants.horizontal` only switches
    // from items-center to items-start via `has-[>[data-slot=field-content]]`,
    // so a plain wrapper leaves the switch vertically centred against a
    // two-line label+description block instead of aligned to the label.
    <Field orientation="horizontal">
      <Switch id={id} checked={checked} onCheckedChange={onChange} />
      <FieldContent>
        <FieldLabel htmlFor={id}>{label}</FieldLabel>
        <FieldDescription>{description}</FieldDescription>
      </FieldContent>
    </Field>
  );
}

const GRID = "grid grid-cols-1 gap-4 @lg/settings:grid-cols-2 @3xl/settings:grid-cols-3";

function ReviewRosterForm({
  endpoint, onDirtyChange,
}: {
  endpoint: ConfigPath;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const { t } = useTranslation();
  const { data, error, refetch } = useConfig(endpoint);
  const save = useSaveConfig(endpoint);
  const { draft, setDraft, dirty, reset } = useDraft(data as ReviewDoc | undefined);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty, onDirtyChange]);

  if (!draft) return <QueryFeedback error={error} onRetry={refetch} />;
  const reviewers = draft.reviewers ?? [];
  const budget = draft.lengthBudget;

  const setReviewer = (index: number, patch: Partial<ReviewerEntry>) => {
    setDraft({
      ...draft,
      reviewers: reviewers.map((r, i) => (i === index ? { ...r, ...patch } : r)),
    });
  };
  const setBudget = (patch: Partial<LengthBudget>) =>
    setDraft({ ...draft, lengthBudget: { ...budget, ...patch } });

  // The server 422s on an inverted range (`ReviewConfig._validate_bullet_ranges`).
  // Catching it inline beats a round-trip that reads as "save is broken".
  const roleRangeError =
    budget.minBulletsPerRole > budget.maxBulletsPerRole
      ? "Minimum cannot exceed the maximum."
      : undefined;
  const projectRangeError =
    budget.minBulletsPerProject > budget.maxBulletsPerProject
      ? "Minimum cannot exceed the maximum."
      : undefined;
  const canSave = !roleRangeError && !projectRangeError;

  return (
    <>
      {error && <QueryFeedback error={error} onRetry={refetch} />}
      <fieldset disabled={save.isPending} className="flex min-w-0 flex-col gap-7">
      <FieldSet>
        <FieldLegend>Rounds</FieldLegend>
        <div className="grid grid-cols-1 gap-4 @lg/settings:grid-cols-2">
          <NumberField
            id="maxRounds"
            label="Max rounds"
            min={1}
            description="Set how many times the app can write and check the draft. It keeps the best version."
            value={draft.maxRounds}
            onChange={(v) => setDraft({ ...draft, maxRounds: v })}
          />
          <NumberField
            id="scoreThreshold"
            label="Score threshold"
            description="The app can stop a review early when the draft reaches this total score."
            value={draft.scoreThreshold}
            onChange={(v) => setDraft({ ...draft, scoreThreshold: v })}
          />
        </div>
      </FieldSet>

      <FieldSet>
        <FieldLegend>Pipeline</FieldLegend>
        <SwitchField
          id="merged-advisory"
          label="Merge advisory reviews into one call"
          description="Group the reviews that count toward the score to save time and money. Turn this off to run those reviews one at a time."
          checked={draft.mergedAdvisory}
          onChange={(v) => setDraft({ ...draft, mergedAdvisory: v })}
        />
        <SwitchField
          id="evidence-portfolio-enabled"
          label="Evidence portfolio planning"
          description="Experimental: rank requirements and freeze the work and project evidence used by the writer."
          checked={draft.evidencePortfolioEnabled}
          onChange={(v) => setDraft({ ...draft, evidencePortfolioEnabled: v })}
        />
        <div className="grid grid-cols-1 gap-4 @lg/settings:grid-cols-2">
          <TierToggle
            label={t("model.tierNames.writer")}
            nameKey="model.tierNames.writer"
            value={draft.tailorTier}
            onChange={(tier) => setDraft({ ...draft, tailorTier: tier })}
          />
          <TierToggle
            label={t("model.tierNames.reviser")}
            nameKey="model.tierNames.reviser"
            value={draft.reviserTier}
            onChange={(tier) => setDraft({ ...draft, reviserTier: tier })}
          />
        </div>
      </FieldSet>

      <FieldSet>
        <FieldLegend>Reviewers</FieldLegend>
        <FieldDescription>
          Turn on Gate when a check must pass. If it fails, the draft can't pass. That reviewer gives no score, so weight and score bands are off.
        </FieldDescription>
        <Table containerLabel="Reviewer settings table">
          <TableHeader>
            <TableRow>
              <TableHead>Reviewer</TableHead>
              <TableHead>Gate</TableHead>
              <TableHead>Weight</TableHead>
              <TableHead>Score bands</TableHead>
              <TableHead>Model tier</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {reviewers.map((r, i) => (
              <TableRow key={r.name}>
                <TableCell className="w-2/5 min-w-56 align-top whitespace-normal [overflow-wrap:anywhere]">
                  <div className="font-medium">{r.name}</div>
                  {REVIEWER_NOTE_KEYS[r.name] && (
                    <div className="text-xs leading-snug text-muted-foreground">
                      {t(REVIEWER_NOTE_KEYS[r.name])}
                    </div>
                  )}
                </TableCell>
                <TableCell className="align-top">
                  <Switch
                    aria-label={`${r.name} gate`}
                    checked={r.gate}
                    onCheckedChange={(v: boolean) => setReviewer(i, { gate: v })}
                  />
                </TableCell>
                <TableCell className="align-top">
                  <Input
                    type="number"
                    aria-label={`${r.name} weight`}
                    className="w-20"
                    // Preserved, not zeroed: un-gating should restore the
                    // weight you had, not hand back a silent 0-weight reviewer.
                    disabled={r.gate}
                    value={r.weight}
                    onChange={(e) => setReviewer(i, { weight: Number(e.target.value || 0) })}
                  />
                  {r.gate && (
                    <div className="mt-1 text-xs text-muted-foreground">not scored</div>
                  )}
                </TableCell>
                <TableCell className="align-top">
                  <Switch
                    aria-label={`${r.name} score bands`}
                    disabled={r.gate}
                    checked={r.scoreBands}
                    onCheckedChange={(v: boolean) => setReviewer(i, { scoreBands: v })}
                  />
                </TableCell>
                <TableCell className="align-top">
                  <Select
                    value={r.modelTier}
                    onValueChange={(v) => v && setReviewer(i, { modelTier: v })}
                  >
                    <SelectTrigger
                      aria-label={t("model.reviewerTier", { reviewer: r.name })}
                      className="w-32"
                    >
                      <SelectValue>{(v) => modelTierLabel(t, String(v ?? r.modelTier))}</SelectValue>
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {MODEL_TIERS.map((tier) => (
                          <SelectItem key={tier} value={tier}>
                            {modelTierLabel(t, tier)}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </FieldSet>

      <FieldSet>
        <FieldLegend>Resume shape</FieldLegend>
        <FieldDescription>
          Used by the writer, reviser, and advisory panel. Minimums stay within
          the evidence in your profile, so they do not require invented claims.
          Choose one or two pages in Rendering. One-page drafts use lower bullet
          limits and preserve space for experience and projects.
        </FieldDescription>

        <FieldSet className="gap-3">
          <FieldLegend variant="label">Length</FieldLegend>
          <div className={GRID}>
            <NumberField
              id="maxExperiences" label="Max experiences"
              value={budget.maxExperiences}
              onChange={(v) => setBudget({ maxExperiences: v })}
            />
            <NumberField
              id="maxProjects" label="Max projects"
              value={budget.maxProjects}
              onChange={(v) => setBudget({ maxProjects: v })}
            />
            <NumberField
              id="maxEvidenceOwners" label="Max work and project entries"
              value={budget.maxEvidenceOwners}
              onChange={(v) => setBudget({ maxEvidenceOwners: v })}
            />
            <NumberField
              id="targetTotalBullets" label="Target total bullets"
              value={budget.targetTotalBullets}
              onChange={(v) => setBudget({ targetTotalBullets: v })}
            />
          </div>
        </FieldSet>

        <FieldSet className="gap-3">
          <FieldLegend variant="label">Depth</FieldLegend>
          <FieldDescription>
            How much space each selected role or project can use.
          </FieldDescription>
          <div className={GRID}>
            <NumberField
              id="minBulletsPerRole" label="Min bullets per role"
              value={budget.minBulletsPerRole} invalid={roleRangeError}
              onChange={(v) => setBudget({ minBulletsPerRole: v })}
            />
            <NumberField
              id="maxBulletsPerRole" label="Max bullets per role"
              value={budget.maxBulletsPerRole} invalid={roleRangeError}
              onChange={(v) => setBudget({ maxBulletsPerRole: v })}
            />
            <NumberField
              id="minBulletsPerProject" label="Min bullets per project"
              value={budget.minBulletsPerProject} invalid={projectRangeError}
              onChange={(v) => setBudget({ minBulletsPerProject: v })}
            />
            <NumberField
              id="maxBulletsPerProject" label="Max bullets per project"
              value={budget.maxBulletsPerProject} invalid={projectRangeError}
              onChange={(v) => setBudget({ maxBulletsPerProject: v })}
            />
            <NumberField
              id="minAspectsPerOwner" label="Min aspects per entry"
              description="Each entry should cover different types of contribution, such as scope, impact, or technique."
              value={budget.minAspectsPerOwner}
              onChange={(v) => setBudget({ minAspectsPerOwner: v })}
            />
          </div>
        </FieldSet>

        <FieldSet className="gap-3">
          <FieldLegend variant="label">Skills</FieldLegend>
          <FieldDescription>
            Aim for this number. It is not a hard cap. The skills section renders
            compact comma-separated categories; long names can wrap. Preserve
            evidenced must-have skills and remove redundant supporting entries
            before cutting work or project evidence.
          </FieldDescription>
          <div className={GRID}>
            <NumberField
              id="targetSkills" label="Target skills"
              value={budget.targetSkills}
              onChange={(v) => setBudget({ targetSkills: v })}
            />
            <NumberField
              id="maxSkillsPerCategory" label="Max skills per category"
              value={budget.maxSkillsPerCategory}
              onChange={(v) => setBudget({ maxSkillsPerCategory: v })}
            />
          </div>
        </FieldSet>
      </FieldSet>

      <Collapsible open={advancedOpen} onOpenChange={setAdvancedOpen}>
        <CollapsibleTrigger className="flex items-center gap-1.5 text-sm font-medium text-muted-foreground transition-colors duration-150 ease-out-strong hover:text-foreground">
          <ChevronRight
            aria-hidden="true"
            className={cn(
              "size-4 transition-transform duration-200 ease-out-strong motion-reduce:transition-none",
              advancedOpen && "rotate-90",
            )}
          />
          Advanced
        </CollapsibleTrigger>
        {/* Base UI measures the panel and publishes --collapsible-panel-height,
            so this transitions to real content height with no magic number.
            The open state IS the variable and the starting/ending styles
            collapse to zero — the same shape components/ui/accordion.tsx uses,
            because those are the attributes Base UI sets on a transition. */}
        <CollapsibleContent className="h-(--collapsible-panel-height) overflow-hidden transition-[height,opacity] duration-200 ease-out-strong data-ending-style:h-0 data-ending-style:opacity-0 data-starting-style:h-0 data-starting-style:opacity-0 motion-reduce:transition-[opacity]">
          <div className="grid grid-cols-1 gap-4 pt-4 sm:grid-cols-2">
            <NumberField
              id="provenanceRetryBudget"
              label="Provenance retry budget"
              description="If a draft fails only because of its citation IDs, let the app try again. Set this to 0 to count those tries toward the usual round limit."
              value={draft.provenanceRetryBudget}
              onChange={(v) => setDraft({ ...draft, provenanceRetryBudget: v })}
            />
            <Field>
              <FieldLabel htmlFor="styleGuidePath">Style guide path</FieldLabel>
              <Input
                id="styleGuidePath"
                value={draft.styleGuidePath}
                onChange={(e) => setDraft({ ...draft, styleGuidePath: e.target.value })}
              />
              <FieldDescription>
                The writer follows the rules in this Markdown file.
              </FieldDescription>
            </Field>
            <div className="sm:col-span-2">
              <SwitchField
                id="early-stop-on-regression"
                label="Stop early on regression"
                description="Stop writing new drafts when the latest score drops below the best score. This saves the rounds still available."
                checked={draft.earlyStopOnRegression}
                onChange={(v) => setDraft({ ...draft, earlyStopOnRegression: v })}
              />
            </div>
          </div>
        </CollapsibleContent>
      </Collapsible>

      </fieldset>
      <SaveBar
        dirty={dirty}
        saving={save.isPending}
        canSave={canSave}
        onSave={() => save.mutate(draft)}
        onDiscard={reset}
      />
    </>
  );
}
