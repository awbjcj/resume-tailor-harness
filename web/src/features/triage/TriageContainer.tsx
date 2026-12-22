import "@/i18n/interaction-copy-selection";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";

import { BulkActionBar } from "@/components/BulkActionBar";
import { BulkPreviewButton } from "@/components/BulkPreviewButton";
import { EmptyState } from "@/components/EmptyState";
import { JobModal } from "@/components/JobModal";
import { JobTable } from "@/components/JobTable";
import { PageHeader } from "@/components/PageHeader";
import { PageFeedback } from "@/components/QueryFeedback";
import { StaleQuickFilters } from "@/components/StaleQuickFilters";
import { Button } from "@/components/ui/button";
import { useBoardQuery, type TriageItem } from "@/features/board/use-board-query";
import { useBulkAction } from "@/features/board/use-bulk-action";
import { useJobNavigation } from "@/features/board/use-job-navigation";
import { useSelection } from "@/features/board/use-selection";
import { JobQuickActions } from "@/features/board/JobQuickActions";
import { useBoardFilters } from "@/features/shortlist/use-board-filters";
import { recency } from "@/lib/format";
import type { FilterState } from "@/lib/filters/types";

import { TriageFilters } from "./TriageFilters";

type TriageNoteRow = {
  status?: string;
  rejectReason?: string | null;
  rejectCategory?: string | null;
  postedAt?: string | null;
};

function TriageNote({ row }: { row: TriageNoteRow }) {
  if (row.rejectReason) {
    const label =
      row.status === "filtered" || row.rejectCategory === "filtered"
        ? "Filtered out"
        : "Rejected";
    return (
      <div
        className="flex min-w-0 items-start gap-2 whitespace-normal"
        title={row.rejectReason}
      >
        <span
          aria-hidden
          className="mt-1.5 size-1.5 shrink-0 rounded-full bg-destructive"
        />
        <span
          className="line-clamp-3 min-w-0 text-sm text-destructive [overflow-wrap:anywhere]"
          aria-label={`${label}: ${row.rejectReason}`}
        >
          <span className="font-medium">{label}:</span> {row.rejectReason}
        </span>
      </div>
    );
  }
  const posted = recency(row.postedAt);
  return posted ? (
    <span className="whitespace-nowrap text-sm text-foreground">Posted {posted}</span>
  ) : null;
}

export function TriageContainer() {
  const { t } = useTranslation();
  const [archived, setArchived] = useState(false);
  const [rawFilter, setRawFilter] = useBoardFilters("recency");
  const filter: FilterState = { ...rawFilter, fitMin: null, maxFit: null };
  const setFilter = (next: FilterState) =>
    setRawFilter({ ...next, fitMin: null, maxFit: null });
  const { rows, facets, total, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, error, refetch } =
    useBoardQuery<TriageItem>("triage", filter, { archived });
  const selection = useSelection();
  const { reconcile } = selection;
  const bulk = useBulkAction("triage");
  const [params, setParams] = useSearchParams();

  useEffect(() => {
    reconcile(rows.map((row) => row.jobId), total);
  }, [rows, total, reconcile]);

  const openId = params.get("job");
  const loadedIds = rows.map((row) => row.jobId);

  const openJob = (id: number) =>
    setParams(
      (p) => {
        p.set("job", String(id));
        return p;
      },
      { replace: true },
    );
  const closeJob = () =>
    setParams(
      (p) => {
        p.delete("job");
        return p;
      },
      { replace: true },
    );

  const nav = useJobNavigation(
    loadedIds,
    openId ? Number(openId) : null,
    openJob,
    { hasNextPage, isFetchingNextPage, fetchNextPage },
  );

  if (error || isLoading) return <PageFeedback title={t("nav.triage")} error={error} onRetry={refetch} />;

  const allLoadedSelected =
    rows.length > 0 && rows.every((row) => selection.isSelected(row.jobId));
  const bulkSelection = { mode: selection.mode, ids: selection.ids };
  const bulkArgs = { selection: bulkSelection, filter, archived };
  const action: "restore" | "archive" = archived ? "restore" : "archive";

  return (
    <>
      <PageHeader
        title="Triage"
        className="mb-5"
      />
      <TriageFilters
        filter={filter}
        facets={facets}
        total={total}
        archived={archived}
        onArchivedChange={setArchived}
        onChange={setFilter}
      />
      {!rows.length ? (
        <EmptyState
          title="Nothing to triage"
          body="Get new jobs or show jobs you archived."
        />
      ) : (
        <>
          <StaleQuickFilters
            value={filter.staleMinDays}
            onSelect={(days) => {
              setFilter({ ...filter, staleMinDays: days });
              if (days != null) selection.selectAllMatching(total);
            }}
          />
          <BulkActionBar
            count={selection.count}
            isAllMatching={selection.isAllMatching}
            pageCount={rows.length}
            total={total}
            onSelectAllMatching={() => selection.selectAllMatching(total)}
            onClear={selection.clear}
          >
            <BulkPreviewButton
              label={archived ? "Restore" : "Archive"}
              title={t(archived ? "interactionCopy.selection.restoreJobs" : "interactionCopy.selection.archiveJobs", { count: selection.count, formattedCount: selection.count.toLocaleString() })}
              preview={() => bulk.preview({ ...bulkArgs, action })}
              run={() =>
                bulk.run({ ...bulkArgs, action }).then((result) => {
                  selection.clear();
                  return result;
                })
              }
            />
            <BulkPreviewButton
              label="Delete"
              title={t("interactionCopy.selection.deleteJobs", { count: selection.count, formattedCount: selection.count.toLocaleString() })}
              confirmLabel="Confirm delete"
              variant="destructive"
              preview={() => bulk.preview({ ...bulkArgs, action: "delete" })}
              run={() =>
                bulk.run({ ...bulkArgs, action: "delete" }).then((result) => {
                  selection.clear();
                  return result;
                })
              }
            />
          </BulkActionBar>
          <JobTable
            rows={rows}
            selection={selection}
            onToggle={selection.toggle}
            onOpen={openJob}
            onToggleAll={(checked) => (checked ? selection.selectPage(loadedIds) : selection.clear())}
            allChecked={allLoadedSelected}
            actions={(row) => (
              <JobQuickActions
                jobId={row.jobId}
                url={row.url}
                archived={archived}
                allowDelete
              />
            )}
            statusColumn={false}
            fitColumn={false}
            extraColumn={{
              header: "Notes",
              render: (row) => <TriageNote row={row} />,
            }}
          />
          {hasNextPage && (
            <div className="mt-5 flex justify-center">
              <Button
                variant="outline"
                onClick={() => fetchNextPage()}
                disabled={isFetchingNextPage}
              >
                {isFetchingNextPage ? "Loading..." : "Load more"}
              </Button>
            </div>
          )}
        </>
      )}
      {openId && (
        <JobModal
          jobId={Number(openId)}
          onClose={closeJob}
          onPrev={nav.goPrev}
          onNext={nav.goNext}
          hasPrev={nav.hasPrev}
          hasNext={nav.hasNext}
          isLoadingNext={nav.isLoadingNext}
        />
      )}
    </>
  );
}
