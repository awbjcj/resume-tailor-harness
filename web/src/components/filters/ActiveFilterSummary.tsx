import "@/i18n/interaction-copy-filters";
import { XIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { facetLabel } from "@/i18n/facet-labels";
import type { FilterState } from "@/lib/filters/types";

const SET_KEYS: (keyof FilterState)[] = [
  "source",
  "status",
  "remote",
  "sponsorship",
  "seniority",
  "employmentType",
  "industry",
  "country",
  "region",
  "city",
  "companySize",
  "skills",
];

export function ActiveFilterSummary({
  filter,
  onRemove,
  onClear,
}: {
  filter: FilterState;
  onRemove: (key: keyof FilterState, value: string) => void;
  onClear: () => void;
}) {
  const { i18n } = useTranslation();
  // Chips key removal off the raw wire value while displaying readable labels.
  const chips: { key: keyof FilterState; value: string; label: string }[] = [];
  for (const key of SET_KEYS) {
    for (const value of filter[key] as Set<string>) {
      const label = facetLabel(key, value, i18n.resolvedLanguage);
      chips.push({ key, value, label });
    }
  }

  const scalars: { key: keyof FilterState; value: string; label: string }[] = [];
  const scalar = (key: keyof FilterState, value: string) =>
    scalars.push({ key, value, label: value });
  if (filter.q.trim()) scalar("q", `Search: ${filter.q.trim()}`);
  if (filter.rejectReason.trim())
    scalar("rejectReason", `Reason: ${filter.rejectReason.trim()}`);
  if (filter.fitMin != null) scalar("fitMin", `Fit >= ${filter.fitMin}`);
  if (filter.maxFit != null) scalar("maxFit", `Fit <= ${filter.maxFit}`);
  if (filter.salaryMin != null) scalar("salaryMin", `Salary >= ${filter.salaryMin}`);
  if (filter.staleDays != null) scalar("staleDays", `Posted <= ${filter.staleDays}d`);
  if (filter.staleMinDays != null) scalar("staleMinDays", `Posted > ${filter.staleMinDays}d`);

  if (!chips.length && !scalars.length) return null;

  return (
    <div role="group" aria-label="Active filters" className="mt-3 flex flex-wrap items-center gap-1.5 border-t pt-3">
      {[...chips, ...scalars].map(({ key, value, label }) => (
        <Button
          key={`${key}:${value}`}
          size="sm"
          variant="secondary"
          className="h-auto min-h-8 min-w-0 max-w-full rounded-lg px-2.5 py-1 text-left text-xs whitespace-normal"
          onClick={() => onRemove(key, value)}
        >
          <span className="min-w-0 [overflow-wrap:anywhere]">{label}</span>
          <XIcon data-icon="inline-end" aria-hidden="true" />
        </Button>
      ))}
      <Button variant="link" size="sm" className="ml-auto h-auto px-2 py-0" onClick={onClear}>
        Clear all
      </Button>
    </div>
  );
}
