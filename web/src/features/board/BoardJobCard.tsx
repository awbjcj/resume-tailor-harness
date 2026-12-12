import type { ReactNode } from "react";

import { FitMeter } from "@/components/FitMeter";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { locationLabel } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { PipelineItem, ShortlistItem } from "./use-board-query";

export type BoardJobCardProps<T extends PipelineItem | ShortlistItem> = {
  row: T;
  onOpen: () => void;
  selected?: boolean;
  onSelect?: (checked: boolean) => void;
  footer?: ReactNode;
};

export function BoardJobCard({
  row, onOpen, selected, onSelect, footer, children,
}: BoardJobCardProps<PipelineItem | ShortlistItem> & { children: ReactNode }) {
  const location = locationLabel(row);
  return (
    <Card data-selected={selected ?? false} className="job-card board-job-card min-h-0 gap-3 rounded-xl p-4">
      <div className="relative min-w-0">
        {onSelect && (
          <Checkbox
            className="absolute top-1 left-0 z-1 pointer-coarse:size-5 pointer-coarse:after:-inset-y-3"
            checked={selected}
            onCheckedChange={(value) => onSelect(Boolean(value))}
            aria-label={`Select ${row.company ?? "job"} ${row.title ?? ""}`.trim()}
          />
        )}
        <button
          type="button"
          onClick={onOpen}
          className="group block w-full min-w-0 cursor-pointer rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-4 focus-visible:ring-offset-card [overflow-wrap:anywhere]"
        >
          <div className={cn("flex items-start gap-3", onSelect && "pl-7 pointer-coarse:pl-8")}>
            <div className="min-w-0 flex-1">
              <div className="text-lg font-semibold leading-snug tracking-tight group-hover:text-primary">
                {row.title ?? "—"}
              </div>
              <div className="mt-1 text-sm text-muted-foreground">
                {row.company ?? "—"}{location && <> · {location}</>}
              </div>
            </div>
            <FitMeter score={row.fitScore} />
          </div>
          {children}
        </button>
      </div>
      {footer && <div className="mt-auto border-t pt-3 text-muted-foreground pointer-coarse:[&_:is(button,a)]:min-h-11 pointer-coarse:[&_:is(button,a)]:min-w-11">{footer}</div>}
    </Card>
  );
}
