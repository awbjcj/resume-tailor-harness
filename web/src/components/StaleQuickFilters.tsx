// One-click entry point into the archive/delete workflow: pick a staleness
// bucket, and every job matching it (not just the loaded page) is selected
// via the existing "select all matching" scope -- the bulk action bar below
// then does the actual archive/delete.
import { useId, useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { cn } from "@/lib/utils";

const STALE_QUICK_OPTIONS = [30, 45, 60, 90] as const;

export function StaleQuickFilters({
  value,
  onSelect,
  viewToggle,
}: {
  value: number | null;
  onSelect: (days: number | null) => void;
  /** Board card/list toggle, rendered at the end of this same row when the page has one. */
  viewToggle?: ReactNode;
}) {
  const controls = useId();
  const [expanded, setExpanded] = useState(false);
  const active =
    value != null && (STALE_QUICK_OPTIONS as readonly number[]).includes(value)
      ? [String(value)]
      : [];

  return (
    <div role="group" aria-label="Quick-select stale jobs" className="mb-4 @container/stale">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          aria-controls={controls}
          aria-expanded={expanded}
          className={cn("h-11 @3xl/stale:hidden", active.length > 0 && "border-primary text-primary")}
          onClick={() => setExpanded(!expanded)}
        >
          Select stale
          <ChevronDown aria-hidden="true" className={cn("motion-safe:transition-transform", expanded && "rotate-180")} />
        </Button>
        <span className="hidden text-sm font-medium @3xl/stale:inline">
          Select stale
        </span>
        <div
          id={controls}
          className={cn(
            "order-last basis-full flex-wrap items-center gap-2 @3xl/stale:order-none @3xl/stale:flex @3xl/stale:flex-1",
            expanded ? "flex" : "hidden",
          )}
        >
          <ToggleGroup
            aria-label="Select jobs by posted age"
            value={active}
            className="gap-1"
            onValueChange={(next) => {
              const picked = next.at(-1);
              onSelect(picked ? Number(picked) : null);
            }}
          >
            {STALE_QUICK_OPTIONS.map((days) => (
              <ToggleGroupItem
                key={days}
                value={String(days)}
                aria-label={`Select every job posted more than ${days} days ago`}
                className="rounded-md bg-card px-2 text-xs font-medium aria-pressed:bg-accent aria-pressed:text-accent-foreground @max-3xl/stale:min-h-11 pointer-coarse:min-h-11"
              >
                {days}+ days
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <span className="flex-1 basis-52 text-xs leading-relaxed text-muted-foreground">
            Selects every matching job so you can archive or delete it below.
          </span>
        </div>
        {viewToggle && <div className="ml-auto">{viewToggle}</div>}
      </div>
    </div>
  );
}
