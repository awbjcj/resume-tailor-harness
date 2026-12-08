import "@/i18n/interaction-copy-notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import ReactMarkdown from "react-markdown";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type Prompt = components["schemas"]["GmailReadApprovalOut"];

export function GmailSyncApproval({ runId }: { runId: string }) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const queryKey = ["gmail-sync-approval", runId];
  const path = "/api/gmail/sync/{run_id}/approval";
  const params = { path: { run_id: runId } };
  const { data: prompt } = useQuery({
    queryKey,
    queryFn: () => unwrap(api.GET(path, { params })),
    refetchInterval: 1500,
    gcTime: 0,
  });
  const decision = useMutation({
    mutationFn: async ({ approvalId, choice }: { approvalId: string; choice?: string }) => {
      if (choice === undefined) {
        await unwrap(api.POST("/api/runs/{run_id}/cancel", { params }));
      } else {
        await unwrap(api.POST(path, { params, body: { approvalId, choice } }));
      }
    },
    onSuccess: (_, { approvalId }) => {
      client.setQueryData<Prompt | null>(queryKey, (current) => current?.id === approvalId ? null : current);
    },
    onSettled: () => client.invalidateQueries({ queryKey }),
  });

  if (!prompt) return null;

  return (
    <Dialog open>
      <DialogContent showCloseButton={false} className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("interactionCopy.notifications.gmailApprovalTitle")}</DialogTitle>
          <DialogDescription>{prompt.title}</DialogDescription>
        </DialogHeader>
        {prompt.message !== prompt.title && (
          <div className="max-h-48 space-y-2 overflow-y-auto wrap-anywhere">
            <ReactMarkdown disallowedElements={["a", "img"]} unwrapDisallowed skipHtml>{prompt.message}</ReactMarkdown>
          </div>
        )}
        {prompt.choices.some(({ value }) => value === "ALLOW_TOOL_ALWAYS") && (
          <p className="text-muted-foreground">{t("interactionCopy.notifications.gmailApprovalPersistent")}</p>
        )}
        <div className="flex flex-wrap gap-2">
          {prompt.choices.map(({ value, label }) => (
            <Button key={value} variant={value === "ALLOW_ONCE" ? "default" : "outline"}
              disabled={decision.isPending} onClick={() => decision.mutate({ approvalId: prompt.id, choice: value })}>
              {label}
            </Button>
          ))}
          {!prompt.choices.some(({ value }) => value === "DENY_ONCE") && (
            <Button variant="outline" disabled={decision.isPending} onClick={() => decision.mutate({ approvalId: prompt.id })}>
              {t("interactionCopy.notifications.gmailApprovalCancel")}
            </Button>
          )}
        </div>
        {decision.isError && <p role="alert" className="text-destructive">{decision.error.message}</p>}
      </DialogContent>
    </Dialog>
  );
}
