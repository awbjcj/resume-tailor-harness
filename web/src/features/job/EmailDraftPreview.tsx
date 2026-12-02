import { useRef } from "react";
import { Check, Copy, Save } from "lucide-react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { localizeRunError } from "@/i18n/dynamic-labels";
import { draftApprovalFrom, useSaveEmailDraft, type EmailDraft } from "./use-email-drafts";

export function EmailDraftPreview({ draft, jobId }: { draft: EmailDraft; jobId: number }) {
  const { t, i18n } = useTranslation();
  const save = useSaveEmailDraft(jobId);
  const saveButton = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const approval = save.variables?.approval ? null : draftApprovalFrom(save.error);
  const saved = draft.state === "saved";

  async function copyBody() {
    try {
      await navigator.clipboard.writeText(draft.body);
      toast.success(t("emailDraft.copied"));
    } catch {
      toast.error(t("emailDraft.copyFailed"));
    }
  }

  return (
    <section className="min-w-0 space-y-4 border-t pt-4 wrap-anywhere">
      <header>
        <p className="text-sm text-muted-foreground">To: {draft.toAddr || "(fill in Gmail)"}</p>
        <h3 className="mt-1 text-base leading-snug font-semibold">{draft.subject}</h3>
      </header>
      <p className="rounded-lg border bg-muted/30 p-3 text-sm leading-relaxed whitespace-pre-wrap sm:p-4">{draft.body}</p>
      {save.error && !approval && <p role="alert" className="text-destructive">{localizeRunError(save.error.message, i18n.resolvedLanguage)}</p>}
      <div className="flex flex-wrap justify-end gap-2">
        <Button size="sm" variant="outline" onClick={() => void copyBody()}><Copy aria-hidden="true" />Copy body</Button>
        <Button ref={saveButton} size="sm" focusableWhenDisabled disabled={save.isPending || saved}
          onClick={() => save.mutate({ draftId: draft.id })}>
          {save.isPending ? <Spinner aria-hidden="true" /> : saved ? <Check aria-hidden="true" /> : <Save aria-hidden="true" />}
          {saved ? "Saved to Gmail" : save.isPending ? t("emailDraft.saving") : "Save to Gmail drafts"}
        </Button>
      </div>
      <AlertDialog open={Boolean(approval)} onOpenChange={(open) => { if (!open) save.reset(); }}>
        <AlertDialogContent initialFocus={cancel} finalFocus={saveButton}>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("emailDraft.approval")}</AlertDialogTitle>
            <AlertDialogDescription className="text-start whitespace-pre-wrap">{save.error?.message}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel ref={cancel}>{t("common.cancel")}</AlertDialogCancel>
            <Button onClick={() => { if (approval) save.mutate({ draftId: draft.id, approval }); }}>
              {t("emailDraft.allowOnce")}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}
