import { useState } from "react";
import { PencilLine } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { applicationStatusLabel } from "@/features/applications/application-labels";
import type { components } from "@/lib/api/schema";
import { ApplicationTimeline } from "./ApplicationTimeline";
import { useUpsertApplication } from "./use-job-mutations";

type ApplicationStatus = components["schemas"]["ApplicationStatus"];
type ApplicationEditorProps = {
  jobId: number;
  application: components["schemas"]["ApplicationOut"] | null;
};
const STATUS_VALUES = [
  "ready", "submitted", "interview", "offer", "rejected", "closed",
] as const satisfies readonly ApplicationStatus[];

export function ApplicationEditor(props: ApplicationEditorProps) {
  return <ApplicationEditorState key={props.jobId} {...props} />;
}

function ApplicationEditorState({ jobId, application }: ApplicationEditorProps) {
  const { t } = useTranslation();
  const [override, setOverride] = useState<ApplicationStatus | null>(null);
  const [notesDraft, setNotesDraft] = useState<string | null>(null);
  const savedNotes = application?.notes ?? "";
  const saveStatus = useUpsertApplication(jobId);
  const saveNotes = useUpsertApplication(jobId);

  const submitNotes = () => {
    if (notesDraft === null) return;
    if (saveNotes.isPending && saveNotes.variables?.notes === (notesDraft || null)) return;
    saveNotes.mutate({ notes: notesDraft || null }, {
      // A previous save can finish while the user is typing the next edit.
      onSuccess: () => setNotesDraft((current) => current === notesDraft ? null : current),
    });
  };

  return (
    <div className="space-y-5">
      <div className="rounded-xl border bg-card/60 p-4 shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-medium uppercase tracking-[0.14em] text-muted-foreground">
              Current status
            </p>
            <Badge variant="secondary" className="mt-2">
              {applicationStatusLabel(t, application?.status ?? "ready")}
            </Badge>
          </div>
          <Button
            variant="ghost"
            size="sm"
            aria-expanded={override !== null}
            disabled={saveStatus.isPending}
            onClick={() => setOverride(override === null
              ? STATUS_VALUES.find((value) => value === application?.status) ?? "ready"
              : null)}
          >
            <PencilLine aria-hidden="true" />
            Override
          </Button>
        </div>

        {override !== null && (
          <div className="mt-4 grid gap-3 border-t pt-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
            <div className="space-y-1.5">
              <Label htmlFor="application-status-override">Override status</Label>
              <select
                id="application-status-override"
                value={override}
                disabled={saveStatus.isPending}
                onChange={(event) => setOverride(event.target.value as ApplicationStatus)}
                className="h-10 w-full rounded-lg border border-input bg-background px-3 text-sm focus-visible:border-ring focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                {STATUS_VALUES.map((value) => (
                  <option key={value} value={value}>
                    {applicationStatusLabel(t, value)}
                  </option>
                ))}
              </select>
            </div>
            <Button
              onClick={() => saveStatus.mutate({ status: override }, { onSuccess: () => setOverride(null) })}
              disabled={saveStatus.isPending}
            >
              Save
            </Button>
          </div>
        )}
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="application-notes">Application notes</Label>
        <Textarea
          id="application-notes"
          value={notesDraft ?? savedNotes}
          onChange={(event) => {
            const value = event.target.value;
            setNotesDraft(!saveNotes.isPending && value === savedNotes ? null : value);
          }}
          onBlur={submitNotes}
          placeholder="Referral context, recruiter preferences, or general notes"
          className="min-h-24 resize-y"
        />
        <p className="text-xs text-muted-foreground">
          General notes live here; stage-specific notes belong on each event.
        </p>
      </div>

      <ApplicationTimeline jobId={jobId} />
    </div>
  );
}
