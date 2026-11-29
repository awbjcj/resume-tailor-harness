import { useState } from "react";
import { Sparkles } from "lucide-react";
import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { components } from "@/lib/api/schema";
import { formatUserDate } from "@/lib/date-time";

import { CareerLabSetupDialog } from "./CareerLabSetupDialog";
import { useCareerLabSessions } from "./use-career-lab";

type ResumeVersion = components["schemas"]["ResumeVersionOut"];

export function CareerLabTab({
  jobId,
  jobLabel,
  versions,
}: {
  jobId: number;
  jobLabel: string;
  versions: ResumeVersion[];
}) {
  const [open, setOpen] = useState(false);
  const sessions = useCareerLabSessions({ jobId });
  const rows = sessions.data?.sessions ?? [];
  const activeRow = (
    sessions.data?.activeSessions ?? rows
  ).find((row) => row.status === "active");

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <p className="text-sm text-muted-foreground">
          Draft answers for this job, write a message, or plan what to say when you negotiate.
        </p>
        {activeRow ? (
          <p className="text-sm text-muted-foreground">
            There's already a chat for this job. Pick it below to continue.
          </p>
        ) : (
          <Button onClick={() => setOpen(true)}>
            <Sparkles aria-hidden="true" />
            Start a Career Lab chat
          </Button>
        )}
      </div>

      {rows.length ? (
        <ul className="space-y-2">
          {rows.map((row) => (
            <li
              key={row.sessionId}
              className="flex items-center justify-between gap-3 rounded-xl border bg-card px-4 py-3"
            >
              <Link
                to={`/career-lab?session=${row.sessionId}`}
                className="min-w-0 flex-1 hover:underline"
              >
                <span className="block truncate text-sm font-medium">
                  {row.title || row.goal || "Untitled thread"}
                </span>
                <span className="text-xs text-muted-foreground">
                  {row.status === "ended" ? "Completed" : "Open"} ·{" "}
                  {`${row.turnCount} turn${row.turnCount === 1 ? "" : "s"}`} ·{" "}
                  {formatUserDate(row.startedAt)}
                </span>
              </Link>
              {row.status === "ended" ? null : (
                <Badge variant="outline">Continue</Badge>
              )}
            </li>
          ))}
        </ul>
      ) : null}

      {/* Rendered unconditionally: it shows nothing while closed, `open` can
          only be set by the button above (itself withdrawn once a thread is
          open), and staying mounted is what lets the dialog's skill-selection
          recovery survive a thread appearing mid-run. */}
      <CareerLabSetupDialog
        jobId={jobId}
        jobLabel={jobLabel}
        versions={versions}
        open={open}
        onOpenChange={setOpen}
      />
    </div>
  );
}
