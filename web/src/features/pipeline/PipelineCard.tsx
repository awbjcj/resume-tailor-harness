import { StatusBadge } from "@/components/StatusBadge";
import { BoardJobCard, type BoardJobCardProps } from "@/features/board/BoardJobCard";
import type { PipelineItem } from "./use-pipeline";

export function PipelineCard({
  row,
  footer,
  ...props
}: BoardJobCardProps<PipelineItem>) {
  return (
    <BoardJobCard
      {...props}
      row={row}
      footer={
        <div className="flex flex-wrap items-center justify-end gap-1">
          <div className="mr-auto"><StatusBadge status={row.status} /></div>
          {footer}
        </div>
      }
    >
      {row.jdPreview && (
        <p className="mt-3 line-clamp-3 whitespace-pre-line text-sm leading-relaxed text-muted-foreground">
          {row.jdPreview}
        </p>
      )}
    </BoardJobCard>
  );
}
