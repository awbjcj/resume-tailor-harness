import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, ApiError, unwrap } from "@/lib/api/client";
import { watchRun } from "@/lib/runs/sse";
import type { components } from "@/lib/api/schema";

export type EmailDraft = components["schemas"]["EmailDraftOut"];
type RunOut = components["schemas"]["RunOut"];

const key = (jobId: number) => ["email-drafts", jobId];

export function useEmailDrafts(jobId: number, enabled = true) {
  return useQuery<EmailDraft[]>({
    queryKey: key(jobId),
    enabled,
    queryFn: () =>
      unwrap(
        api.GET("/api/jobs/{job_id}/email-drafts", {
          params: { path: { job_id: jobId } },
        }),
      ),
  });
}

export function useGenerateEmailDraft(jobId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      draftType: string;
      instructions?: string;
    }): Promise<RunOut> =>
      unwrap(
        api.POST("/api/jobs/{job_id}/email-draft", {
          params: { path: { job_id: jobId } },
          body,
        }),
      ),
    onSuccess: (run) => {
      watchRun(run.runId, "emailDraft", () =>
        qc.invalidateQueries({ queryKey: key(jobId) }),
      );
    },
    onError: (err: Error) => toast.error(err.message),
  });
}

export function useSaveEmailDraft(jobId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (draftId: number) => {
      const save = (approval?: components["schemas"]["GmailDraftApproval"]) =>
        unwrap(api.POST("/api/email-drafts/{draft_id}/save", {
          params: { path: { draft_id: draftId } },
          body: approval,
        }));
      try {
        return await save();
      } catch (error) {
        if (!(error instanceof ApiError) || error.code !== "GMAIL_APPROVAL_REQUIRED") throw error;
        const details = error.details as components["schemas"]["GmailDraftApproval"] | undefined;
        if (!details?.requestState) throw error;
        if (!window.confirm(error.message)) return null;
        return save(details);
      }
    },
    onSuccess: (draft) => {
      if (!draft) return;
      qc.invalidateQueries({ queryKey: key(jobId) });
      toast.success("Saved to Gmail drafts");
    },
    onError: (err: Error) => toast.error(err.message),
  });
}
