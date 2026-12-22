import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { StatusBadge } from "@/components/StatusBadge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { fieldLabel, locationLabel } from "@/lib/format";

type Row = {
  jobId: number;
  company: string | null;
  title: string | null;
  fitScore: number | null;
  source?: string;
  location?: string | null;
  locationCountry?: string | null;
  locationRegion?: string | null;
  locationCity?: string | null;
  status?: string;
  postedAt?: string | null;
  url?: string | null;
  salaryMin?: number | null;
  salaryMax?: number | null;
  salaryCurrency?: string | null;
  seniority?: string | null;
  employmentType?: string | null;
  remotePolicy?: string | null;
  sponsorshipSignal?: string | null;
  h1BSponsorshipStatus?: "matched" | "no_match" | "unavailable" | null;
  industry?: string | null;
  rejectCategory?: string | null;
  rejectReason?: string | null;
};

type ExtraColumn = {
  header: string;
  render: (row: Row) => ReactNode;
};

function sourceLabel(source: string | undefined): string {
  return source ? fieldLabel(source) : "—";
}

export function JobTable({
  rows,
  selection,
  onToggle,
  onOpen,
  onToggleAll,
  allChecked,
  actions,
  statusColumn = true,
  fitColumn = true,
  extraColumn,
}: {
  rows: Row[];
  selection: { isSelected: (id: number) => boolean };
  onToggle: (id: number, index: number, shift: boolean, ordered: number[]) => void;
  onOpen: (id: number) => void;
  onToggleAll?: (checked: boolean) => void;
  allChecked?: boolean;
  actions?: (row: Row) => ReactNode;
  /** Set false when the caller's rows all share one implicit status (e.g. the
   * shortlist and triage boards) — the column would otherwise be redundant. */
  statusColumn?: boolean;
  /** Triage decisions do not depend on displaying the numeric fit score. */
  fitColumn?: boolean;
  /** Replaces the space freed by hiding the status column with board-specific
   * detail (salary/seniority for the shortlist, reject reason for triage). */
  extraColumn?: ExtraColumn;
}) {
  const { t } = useTranslation();
  const ordered = rows.map((row) => row.jobId);
  return (
    <Table
      role="table"
      containerClassName="@container/jobs rounded-xl border bg-card shadow-card"
      className="min-w-0 table-fixed @max-[60rem]/jobs:block @[60rem]/jobs:[&_td]:px-3 @[60rem]/jobs:[&_td]:py-3.5 [&_th]:px-3"
    >
      <colgroup className="@max-[60rem]/jobs:hidden">
        <col className="w-11" />
        <col />
        {fitColumn && <col className="w-16" />}
        <col className="w-28" />
        <col className="w-[14%]" />
        {statusColumn && <col className="w-32" />}
        {extraColumn && <col className="w-[22%]" />}
        {actions && <col className="w-60" />}
      </colgroup>
      {/* Reflow the same rows and controls on narrow boards so keyboard focus
          and selection survive resizing or opening the navigation sidebar. */}
      <TableHeader role="rowgroup" className="bg-muted/70 @max-[60rem]/jobs:block @max-[60rem]/jobs:[&_th:not(:first-child)]:sr-only [&_th]:text-xs [&_th]:font-semibold [&_th]:text-muted-foreground">
        <TableRow role="row" className="@max-[60rem]/jobs:block">
          <TableHead role="columnheader" className="@max-[60rem]/jobs:block @max-[60rem]/jobs:h-11">
            <label className="flex h-full cursor-pointer items-center gap-3 whitespace-normal">
              <Checkbox
                className="@max-[60rem]/jobs:size-5 @max-[60rem]/jobs:after:-inset-y-3"
                aria-label="Select all loaded jobs"
                checked={allChecked}
                onCheckedChange={(value) => onToggleAll?.(Boolean(value))}
              />
              <span aria-hidden="true" className="@[60rem]/jobs:hidden">Select all loaded jobs</span>
            </label>
          </TableHead>
          <TableHead>{t("applicationTimeline.headers.role")}</TableHead>
          {fitColumn && <TableHead className="text-center">Fit</TableHead>}
          <TableHead>Source</TableHead>
          <TableHead>Location</TableHead>
          {statusColumn && <TableHead>Status</TableHead>}
          {extraColumn && <TableHead>{extraColumn.header}</TableHead>}
          {actions && <TableHead className="text-right">Actions</TableHead>}
        </TableRow>
      </TableHeader>
      <TableBody role="rowgroup" className="@max-[60rem]/jobs:block">
        {rows.map((row, index) => (
          <TableRow
            key={row.jobId}
            role="row"
            data-selected={selection.isSelected(row.jobId)}
            className="cursor-pointer focus-within:bg-accent/50 data-[selected=true]:bg-accent/70 @max-[60rem]/jobs:grid @max-[60rem]/jobs:grid-cols-[1.25rem_minmax(0,1fr)_auto] @max-[60rem]/jobs:gap-x-3 @max-[60rem]/jobs:gap-y-2 @max-[60rem]/jobs:p-3 @max-[60rem]/jobs:[&_td]:p-0"
          >
            <TableCell role="cell" onClick={(event) => event.stopPropagation()}>
              <Checkbox
                className="@max-[60rem]/jobs:size-5 @max-[60rem]/jobs:after:-inset-y-3"
                aria-label={`Select ${row.company ?? "job"} ${row.title ?? ""}`.trim()}
                checked={selection.isSelected(row.jobId)}
                onClick={(event) => {
                  event.stopPropagation();
                }}
                onCheckedChange={(checked, details) => {
                  const nextChecked = Boolean(checked);
                  if (nextChecked === selection.isSelected(row.jobId)) return;
                  const event = details.event as Event & { shiftKey?: boolean };
                  const shift = Boolean(event.shiftKey);
                  onToggle(row.jobId, index, shift, ordered);
                }}
              />
            </TableCell>
            <TableCell role="cell" className={fitColumn ? "min-w-0" : "col-span-2 min-w-0"}>
              <button
                type="button"
                className="block w-full min-w-0 cursor-pointer rounded-sm text-left outline-none hover:text-primary focus-visible:ring-2 focus-visible:ring-ring [overflow-wrap:anywhere]"
                onClick={() => onOpen(row.jobId)}
              >
                <div className="flex min-w-0 flex-col gap-0.5 whitespace-normal">
                  <span
                    className="break-words font-semibold leading-snug"
                    title={row.title ?? undefined}
                  >
                    {row.title ?? "Untitled role"}
                  </span>
                  <span className="sr-only">at</span>
                  <span
                    className="break-words text-xs leading-snug text-muted-foreground"
                    title={row.company ?? undefined}
                  >
                    {row.company ?? "Unknown company"}
                  </span>
                </div>
              </button>
            </TableCell>
            {fitColumn && (
              <TableCell role="cell" className="text-right @[60rem]/jobs:text-center" onClick={() => onOpen(row.jobId)}>
                <Badge variant="secondary" className="h-6 min-w-9 justify-center rounded-md bg-accent font-semibold tabular-nums text-accent-foreground">
                  <span aria-hidden="true" className="@[60rem]/jobs:hidden">Fit</span>
                  {row.fitScore ?? "—"}
                </Badge>
              </TableCell>
            )}
            <TableCell role="cell" className="col-start-3 row-start-2 min-w-0 @max-[60rem]/jobs:max-w-[32cqi] @max-[60rem]/jobs:text-right" onClick={() => onOpen(row.jobId)}>
              <Badge
                variant="outline"
                className="max-w-full font-normal"
                title={row.source ?? undefined}
              >
                <span className="truncate">{sourceLabel(row.source)}</span>
              </Badge>
            </TableCell>
            <TableCell
              role="cell"
              className="col-start-2 row-start-2 min-w-0 whitespace-normal text-muted-foreground [overflow-wrap:anywhere]"
              title={locationLabel(row) ?? undefined}
              onClick={() => onOpen(row.jobId)}
            >
              {locationLabel(row) ?? "—"}
            </TableCell>
            {statusColumn && (
              <TableCell role="cell" className="col-span-2 col-start-2" onClick={() => onOpen(row.jobId)}>
                {row.status ? <StatusBadge status={row.status} /> : "—"}
              </TableCell>
            )}
            {extraColumn && (
              <TableCell
                role="cell"
                className="col-span-2 col-start-2 min-w-0 whitespace-normal text-muted-foreground"
                onClick={() => onOpen(row.jobId)}
              >
                {extraColumn.render(row) ?? "—"}
              </TableCell>
            )}
            {actions && (
              <TableCell role="cell" className="col-span-full text-right text-muted-foreground" onClick={(event) => event.stopPropagation()}>
                <div className="flex flex-wrap justify-end gap-1 @max-[60rem]/jobs:[&>*]:min-h-11 @max-[60rem]/jobs:[&>*]:min-w-11">
                  {actions(row)}
                </div>
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
