import { useId, useState } from "react";
import { Mail } from "lucide-react";
import { useTranslation } from "react-i18next";

import { EmailDraftPreview } from "./EmailDraftPreview";
import { Spinner } from "@/components/ui/spinner";
import { QueryFeedback } from "@/components/QueryFeedback";

import { Button } from "@/components/ui/button";
import {
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import {
  useEmailDrafts,
  useGenerateEmailDraft,
} from "./use-email-drafts";

const TYPES = [
  { value: "follow_up", label: "Follow-up" },
  { value: "thank_you", label: "Thank you" },
  { value: "withdrawal", label: "Withdrawal" },
  { value: "cold_outreach", label: "Cold outreach" },
] as const;

export default function EmailDraftForm({
  jobId,
  defaultType = "follow_up",
  open,
}: {
  jobId: number;
  defaultType?: string;
  open: boolean;
}) {
  const { t } = useTranslation();
  const instructionsId = useId();
  const [draftType, setDraftType] = useState(defaultType);
  const [instructions, setInstructions] = useState("");
  const drafts = useEmailDrafts(jobId, open);
  const generate = useGenerateEmailDraft(jobId);
  const latest = drafts.data?.[0];

  return (
    <DialogContent className="sm:max-w-2xl">
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <Mail className="size-4" aria-hidden="true" /> Draft email
        </DialogTitle>
      </DialogHeader>
      <div role="group" aria-label={t("emailDraft.purpose")} className="flex flex-wrap gap-2">
        {TYPES.map((type) => (
          <Button
            key={type.value}
            size="sm"
            variant={draftType === type.value ? "default" : "outline"}
            aria-pressed={draftType === type.value}
            onClick={() => setDraftType(type.value)}
          >
            {type.label}
          </Button>
        ))}
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={instructionsId} className="font-medium">Optional instructions</label>
        <Textarea
          id={instructionsId}
          rows={2}
          placeholder="Optional instructions (e.g. mention the take-home score)"
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
        />
      </div>
      <Button className="justify-self-start"
        disabled={generate.isPending}
        onClick={() =>
          generate.mutate({
            draftType,
            instructions: instructions || undefined,
          })
        }
      >
        {generate.isPending && (
          <Spinner aria-hidden="true" />
        )}
        Generate draft
      </Button>
      {drafts.isPending && <p role="status" className="text-muted-foreground">{t("emailDraft.loading")}</p>}
      {drafts.isError && <QueryFeedback error={drafts.error} onRetry={drafts.refetch} />}
      {open && latest && <EmailDraftPreview key={latest.id} draft={latest} jobId={jobId} />}
    </DialogContent>
  );
}
