import { BoardJobCard, type BoardJobCardProps } from "@/features/board/BoardJobCard";
import { metaLine } from "@/lib/format";
import type { ShortlistItem } from "@/lib/filters/types";

const SPONSORSHIP_TONE: Record<string, string> = {
  offered: "success",
  denied: "danger",
};

const SKILL_CAP = 7;

export function JobCard({
  row,
  activeSkills,
  ...props
}: BoardJobCardProps<ShortlistItem> & { activeSkills: Set<string> }) {
  // Must-have first, then nice-to-have - same priority the modal groups by.
  const sorted = [...row.skills].sort(
    (a, b) => Number(b.required) - Number(a.required),
  );
  const shown = sorted.slice(0, SKILL_CAP);
  const overflow = sorted.length - shown.length;
  const meta = metaLine(row);
  const sponsorTone =
    row.sponsorshipSignal && SPONSORSHIP_TONE[row.sponsorshipSignal];

  return (
    <BoardJobCard row={row} {...props}>
      {(meta.length > 0 || sponsorTone) && (
        <div className="mt-3 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-muted-foreground">
          {meta.map((part, i) => (
            <span key={part} className="flex min-w-0 items-center gap-1.5">
              {i > 0 && <span aria-hidden className="opacity-40">·</span>}
              {part}
            </span>
          ))}
          {sponsorTone && (
            <span
              className="tone-chip rounded-md px-1.5 py-0.5 text-xs font-medium"
              data-tone={sponsorTone}
            >
              {row.sponsorshipSignal === "offered" ? "sponsors" : "no sponsor"}
            </span>
          )}
        </div>
      )}

      {sorted.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          {shown.map((t) => (
            <span
              key={t.name}
              className="skill-chip min-h-7 rounded-md px-2 text-xs"
              data-covered={t.covered}
              data-active={activeSkills.has(t.name.toLowerCase())}
            >
              {!t.required && <span aria-hidden className="opacity-50">+</span>}
              <span className="min-w-0 [overflow-wrap:anywhere]">{t.name}</span>
            </span>
          ))}
          {overflow > 0 && (
            <span className="text-sm font-medium text-muted-foreground">
              +{overflow} more
            </span>
          )}
        </div>
      )}

      {row.fitRationale && (
        <p className="mt-3 line-clamp-4 text-sm leading-relaxed text-muted-foreground">
          {row.fitRationale}
        </p>
      )}
    </BoardJobCard>
  );
}
