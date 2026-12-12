import {
  ArrowUpRight,
  FileKey2,
  PanelsTopLeft,
  Search,
  Sparkles,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

type Shortcut = {
  to: string;
  label: string;
  detail: string;
  labelKey: `dashboard.shortcuts.${"sources" | "search" | "review" | "skills" | "keys"}`;
  detailKey: `dashboard.shortcuts.${"sourcesDetail" | "searchDetail" | "reviewDetail" | "skillsDetail" | "keysDetail"}`;
  icon: LucideIcon;
};

const SHORTCUTS: Shortcut[] = [
  {
    to: "/settings/sources",
    label: "Sources",
    detail: "Manage job feeds",
    labelKey: "dashboard.shortcuts.sources",
    detailKey: "dashboard.shortcuts.sourcesDetail",
    icon: PanelsTopLeft,
  },
  {
    to: "/settings/search",
    label: "Search settings",
    detail: "Tune discovery filters",
    labelKey: "dashboard.shortcuts.search",
    detailKey: "dashboard.shortcuts.searchDetail",
    icon: Search,
  },
  {
    to: "/settings/review",
    label: "Review workflow",
    detail: "Configure tailoring checks",
    labelKey: "dashboard.shortcuts.review",
    detailKey: "dashboard.shortcuts.reviewDetail",
    icon: Sparkles,
  },
  {
    to: "/profile?tab=skills",
    label: "Profile skills",
    detail: "Tune skill groups",
    labelKey: "dashboard.shortcuts.skills",
    detailKey: "dashboard.shortcuts.skillsDetail",
    icon: Wrench,
  },
  {
    to: "/settings/keys",
    label: "API keys",
    detail: "Connect model providers",
    labelKey: "dashboard.shortcuts.keys",
    detailKey: "dashboard.shortcuts.keysDetail",
    icon: FileKey2,
  },
];

export function QuickAccess() {
  const { t } = useTranslation();
  return (
    <nav aria-label={t("dashboard.shortcutsLabel")} className="min-w-0">
      <h2 className="mb-2 text-sm font-semibold text-muted-foreground">{t("dashboard.quickAccess")}</h2>
      <div className="flex flex-wrap gap-px overflow-hidden rounded-xl bg-border shadow-card ring-1 ring-border">
        {SHORTCUTS.map((shortcut) => (
          <Link
            key={shortcut.to}
            to={shortcut.to}
            aria-label={t("dashboard.openShortcut", {
              label: t(shortcut.labelKey),
              detail: t(shortcut.detailKey),
            })}
            className="group flex min-h-12 min-w-0 flex-1 basis-44 items-center gap-2.5 bg-card px-4 py-3 text-sm font-medium transition-colors hover:bg-accent hover:text-accent-foreground focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
          >
            <shortcut.icon className="size-4 shrink-0 text-primary" aria-hidden="true" />
            <span className="min-w-0 flex-1 wrap-anywhere">{t(shortcut.labelKey)}</span>
            <ArrowUpRight className="size-3.5 shrink-0 text-muted-foreground group-hover:text-primary" aria-hidden="true" />
          </Link>
        ))}
      </div>
    </nav>
  );
}
