import { Archive, ArchiveRestore, ExternalLink, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { CopyApplicationPromptButton } from "@/features/job/CopyApplicationPromptButton";
import { Button, buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useArchiveJob } from "./use-archive-job";
import { useDeleteJob } from "./use-delete-job";

export function JobQuickActions({
  jobId,
  url,
  archived = false,
  allowDelete = false,
}: {
  jobId: number;
  url?: string | null;
  archived?: boolean;
  allowDelete?: boolean;
}) {
  const archiveJob = useArchiveJob();
  const deleteJob = useDeleteJob();
  return (
    <>
      <CopyApplicationPromptButton jobId={jobId} compact />
      {url && (
        <a
          href={url}
          target="_blank"
          rel="noreferrer noopener"
          aria-label="Open posting"
          className={cn(buttonVariants({ size: "icon-sm", variant: "ghost" }))}
        >
          <ExternalLink aria-hidden="true" />
        </a>
      )}
      <Button
        size="icon-sm"
        variant="ghost"
        aria-label={archived ? "Restore job" : "Archive job"}
        disabled={archiveJob.isPending}
        onClick={() => archiveJob.mutate({ jobId, archived: !archived })}
      >
        {archived ? <ArchiveRestore aria-hidden="true" /> : <Archive aria-hidden="true" />}
      </Button>
      {allowDelete && (
        <ConfirmDialog
          trigger={<Button size="icon-sm" variant="ghost" className="text-destructive hover:bg-destructive/10 hover:text-destructive" aria-label="Delete job"><Trash2 aria-hidden="true" /></Button>}
          title="Delete this job?"
          description="Deletion is permanent. Jobs with progress cannot be deleted."
          confirmLabel="Delete"
          confirmDisabled={deleteJob.isPending}
          onConfirm={() => deleteJob.mutateAsync(jobId)}
        />
      )}
    </>
  );
}
