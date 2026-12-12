import "@/i18n/interaction-copy-selection";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";

import { BulkActionBar } from "@/components/BulkActionBar";
import { BulkPreviewButton } from "@/components/BulkPreviewButton";
import { EmptyState } from "@/components/EmptyState";
import { FilterDesk } from "@/components/FilterDesk";
import { JobCard } from "@/components/JobCard";
import { JobTable } from "@/components/JobTable";
import { JobModal } from "@/components/JobModal";
import { PageHeader } from "@/components/PageHeader";
import { PageFeedback } from "@/components/QueryFeedback";
import { StaleQuickFilters } from "@/components/StaleQuickFilters";
import { Button } from "@/components/ui/button";
import {
  type ShortlistItem,
  useBoardQuery,
} from "@/features/board/use-board-query";
import { useBulkAction } from "@/features/board/use-bulk-action";
import { useSelection } from "@/features/board/use-selection";
import { BoardViewToggle } from "@/features/board/BoardViewToggle";
import { JobQuickActions } from "@/features/board/JobQuickActions";
import { useJobNavigation } from "@/features/board/use-job-navigation";
import { useViewMode } from "@/features/board/use-view-mode";
import { useApprove } from "./use-approve";
import { useBoardFilters } from "./use-board-filters";
import { ShortlistDetails } from "./ShortlistDetails";

export function ShortlistContainer() {
  const { t } = useTranslation();
  const [filters, setFilters] = useBoardFilters();
  const { rows, facets, total, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, error, refetch } =
    useBoardQuery<ShortlistItem>("shortlist", filters);
  const selection = useSelection();
  const { reconcile } = selection;
  const bulk = useBulkAction("shortlist");
  const approve = useApprove();
  const [view, setView] = useViewMode("shortlist-view");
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

  if (error || isLoading) return <PageFeedback title={t("nav.shortlist")} error={error} onRetry={refetch} />;

  const avg = rows.length
    ? Math.round(rows.reduce((sum, row) => sum + (row.fitScore ?? 0), 0) / rows.length)
    : 0;
  const sponsored = rows.filter((row) => row.sponsorshipSignal === "offered").length;
  const bulkSelection = { mode: selection.mode, ids: selection.ids };
  const bulkArgs = { selection: bulkSelection, filter: filters };

  return (
    <>
      <PageHeader
        title="Shortlist"
        className="mb-5 items-center"
        actions={rows.length > 0 ? (
          <dl className="flex min-w-0 flex-wrap items-center gap-x-5 gap-y-1 text-sm text-muted-foreground">
            <div className="flex items-baseline gap-2">
              <dt>Avg fit in view</dt>
              <dd className="text-lg font-semibold tabular-nums text-foreground">{avg}</dd>
            </div>
            <div className="flex items-baseline gap-2">
              <dt>Sponsorship offered in view</dt>
              <dd className="text-lg font-semibold tabular-nums text-foreground">{sponsored}</dd>
            </div>
          </dl>
        ) : null}
      />
      <FilterDesk
        filter={filters}
        facets={facets}
        total={total}
        onChange={setFilters}
        savedViewBoard="shortlist"
      />
      {!rows.length ? (
        <EmptyState
          title={total === 0 ? "Nothing shortlisted yet" : "No jobs loaded"}
          body="Run discovery to score your jobs. The closest matches will show up here."
        />
      ) : (
        <>
          <StaleQuickFilters
            value={filters.staleMinDays}
            onSelect={(days) => {
              setFilters({ ...filters, staleMinDays: days });
              if (days != null) selection.selectAllMatching(total);
            }}
            viewToggle={<BoardViewToggle view={view} onChange={setView} />}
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
              label="Approve"
              title={t("interactionCopy.selection.approveJobs", { count: selection.count, formattedCount: selection.count.toLocaleString() })}
              preview={() => bulk.preview({ ...bulkArgs, action: "approve" })}
              run={() =>
                bulk.run({ ...bulkArgs, action: "approve" }).then((result) => {
                  selection.clear();
                  return result;
                })
              }
            />
            <BulkPreviewButton
              label="Archive"
              title={t("interactionCopy.selection.archiveJobs", { count: selection.count, formattedCount: selection.count.toLocaleString() })}
              preview={() => bulk.preview({ ...bulkArgs, action: "archive" })}
              run={() =>
                bulk.run({ ...bulkArgs, action: "archive" }).then((result) => {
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
          {view === "cards" ? <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,22rem),1fr))] gap-4">
            {rows.map((row) => (
              <JobCard
                key={row.jobId}
                row={row}
                activeSkills={filters.skills}
                selected={selection.isSelected(row.jobId)}
                onSelect={() =>
                  selection.toggle(row.jobId, loadedIds.indexOf(row.jobId), false, loadedIds)
                }
                onOpen={() => openJob(row.jobId)}
                footer={
                  <div className="flex flex-wrap items-center justify-end gap-1 text-muted-foreground">
                    <Button
                      className="mr-auto h-auto min-h-10 min-w-0 flex-1 whitespace-normal px-3 py-2 text-sm"
                      onClick={() => approve.mutate(row.jobId)}
                      disabled={approve.isPending && approve.variables === row.jobId}
                    >
                      Approve for tailoring
                    </Button>
                    <JobQuickActions jobId={row.jobId} url={row.url} />
                  </div>
                }
              />
            ))}
          </div> : (
            <JobTable
              rows={rows}
              selection={selection}
              onToggle={selection.toggle}
              onOpen={openJob}
              onToggleAll={(checked) => checked ? selection.selectPage(loadedIds) : selection.clear()}
              allChecked={rows.every((row) => selection.isSelected(row.jobId))}
              actions={(row) => <><Button size="sm" onClick={() => approve.mutate(row.jobId)}>Approve</Button><JobQuickActions jobId={row.jobId} url={row.url} /></>}
              statusColumn={false}
              extraColumn={{
                header: "Details",
                render: (row) => <ShortlistDetails row={row} />,
              }}
            />
          )}
          {hasNextPage && (
            <div className="mt-5 flex justify-center">
              <Button variant="outline" onClick={() => fetchNextPage()} disabled={isFetchingNextPage}>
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
