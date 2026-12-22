import { fieldLabel, recency, salaryLabel } from "@/lib/format";

type ShortlistDetailsRow = {
  salaryMin?: number | null;
  salaryMax?: number | null;
  salaryCurrency?: string | null;
  salaryPeriod?: string | null;
  industry?: string | null;
  postedAt?: string | null;
};

export function ShortlistDetails({ row }: { row: ShortlistDetailsRow }) {
  const details = [
    {
      label: "Compensation",
      value: salaryLabel(row.salaryMin, row.salaryMax, row.salaryCurrency, row.salaryPeriod),
      className: "font-medium text-success",
    },
    {
      label: "Industry",
      value: row.industry ? fieldLabel(row.industry) : null,
      className: "text-primary",
    },
    {
      label: "Posted",
      value: recency(row.postedAt),
      className: "text-muted-foreground",
    },
  ].filter((detail) => Boolean(detail.value));

  if (!details.length) return null;

  return (
    <div
      className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5 text-sm [overflow-wrap:anywhere]"
      aria-label="Job details"
    >
      {details.map((detail) => (
        <span
          key={detail.label}
          className={detail.className}
          title={`${detail.label}: ${detail.value}`}
        >
          <span className="sr-only">{detail.label}: </span>
          {detail.value}
        </span>
      ))}
    </div>
  );
}
