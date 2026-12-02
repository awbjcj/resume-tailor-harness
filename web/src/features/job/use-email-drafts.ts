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

type DraftApproval = components["schemas"]["GmailDraftApproval"];

export function draftApprovalFrom(error: Error | null): DraftApproval | null {
  if (!(error instanceof ApiError) || error.code !== "GMAIL_APPROVAL_REQUIRED") return null;
  const details = error.details as Partial<DraftApproval> | null;
  if (!details || typeof details.requestState !== "string" || !details.requestState) return null;
  if (details.tool !== "create_draft" && details.tool !== "update_draft") return null;
  return { requestState: details.requestState, tool: details.tool };
}

export function useSaveEmailDraft(jobId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ draftId, approval }: { draftId: number; approval?: DraftApproval }) =>
      unwrap(api.POST("/api/email-drafts/{draft_id}/save", {
        params: { path: { draft_id: draftId } },
        body: approval,
      })),
    onSuccess: (draft) => {
      qc.setQueryData<EmailDraft[]>(key(jobId), (rows) => rows?.map((row) => row.id === draft.id ? draft : row));
      void qc.invalidateQueries({ queryKey: key(jobId) });
      toast.success("Saved to Gmail drafts");
    },
  });
}
