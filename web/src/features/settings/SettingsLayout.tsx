import "@/i18n/password-manager";
import { useLayoutEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Archive,
  Mail,
  Bot,
  ChevronDown,
  FileKey2,
  KeyRound,
  FileText,
  Paintbrush,
  PanelsTopLeft,
  Search,
  SlidersHorizontal,
  Sparkles,
  type LucideIcon,
} from "lucide-react";

import i18n from "@/i18n";

type SettingsNavItem = { to: string; label: string; icon: LucideIcon };

/** Group settings by the task they support, across desktop and mobile. */
export function getSettingsNavigation() {
  const groups = [
    {
      label: "Discovery",
      items: [
        { to: "/settings/search", label: "Search", icon: Search },
        { to: "/settings/sources", label: "Sources", icon: PanelsTopLeft },
        { to: "/settings/pruning", label: "Pruning", icon: SlidersHorizontal },
      ],
    },
    {
      label: "Resumes",
      items: [
        { to: "/settings/review", label: "Review panel", icon: Sparkles },
        { to: "/settings/style-guide", label: "Style guide", icon: Paintbrush },
        { to: "/settings/rendering", label: "Rendering", icon: FileText },
      ],
    },
    {
      label: "Applications",
      items: [
        { to: "/settings/application-profile", label: "Application profile", icon: FileText },
        { to: "/settings/password-manager", label: i18n.t("passwordManager.title"), icon: KeyRound },
        { to: "/settings/notifications", label: "Email & notifications", icon: Mail },
      ],
    },
    {
      label: "AI configuration",
      items: [
        { to: "/settings/keys", label: "API keys & models", icon: FileKey2 },
        { to: "/settings/agent-prompts", label: "Agent prompts", icon: Bot },
      ],
    },
    {
      label: "Workspace",
      items: [
        { to: "/settings/backup", label: "Backup", icon: Archive },
      ],
    },
  ] satisfies ReadonlyArray<{ label: string; items: ReadonlyArray<SettingsNavItem> }>;

  /** Flat projection of every settings destination, in group order. */
  const nav: ReadonlyArray<SettingsNavItem> = groups.flatMap(
    (group) => group.items,
  );
  return { groups, nav };
}

export function SettingsLayout() {
  useTranslation();
  const { groups, nav } = getSettingsNavigation();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const selected = nav.find((item) => item.to === pathname.replace(/\/+$/, "")) ?? nav[0];
  const SelectedIcon = selected.icon;
  const sections = useRef<HTMLDivElement>(null);

  // On a deep link or Back, reveal the active row inside the sticky list
  // without scrolling the form or moving keyboard focus.
  useLayoutEffect(() => {
    const list = sections.current;
    const active = list?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!list || !active || !list.clientHeight) return;
    if (
      active.offsetTop < list.scrollTop ||
      active.offsetTop + active.offsetHeight > list.scrollTop + list.clientHeight
    ) {
      list.scrollTop = active.offsetTop - (list.clientHeight - active.offsetHeight) / 2;
    }
  }, [pathname]);

  return (
    <div className="flex min-w-0 flex-col rounded-xl bg-card text-card-foreground shadow-card ring-1 ring-border lg:flex-row">
      <nav
        aria-label="Settings"
        className="min-w-0 rounded-t-xl border-b bg-muted/45 lg:w-54 lg:shrink-0 lg:rounded-l-xl lg:rounded-tr-none lg:border-r lg:border-b-0 xl:w-59"
      >
        <div className="relative lg:hidden">
          <SelectedIcon aria-hidden="true" className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-primary" />
          <label htmlFor="settings-section" className="pointer-events-none absolute top-2.5 left-12 text-xs font-medium text-muted-foreground">
            Settings section
          </label>
          <select
            id="settings-section"
            value={selected.to}
            onChange={(event) => void navigate(event.target.value)}
            className="w-full min-w-0 cursor-pointer appearance-none rounded-t-xl bg-transparent pt-7 pr-10 pb-2.5 pl-12 text-base font-semibold outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
          >
            {groups.map((group) => (
              <optgroup key={group.label} label={group.label}>
                {group.items.map((item) => (
                  <option key={item.to} value={item.to}>{item.label}</option>
                ))}
              </optgroup>
            ))}
          </select>
          <ChevronDown aria-hidden="true" className="pointer-events-none absolute top-1/2 right-4 size-4 -translate-y-1/2 text-muted-foreground" />
        </div>
        <div
          ref={sections}
          className="sticky top-[calc(var(--app-chrome-height,3.5rem)+1rem)] hidden max-h-[calc(100dvh-var(--app-chrome-height,3.5rem)-2rem)] flex-col gap-4 overflow-y-auto px-2.5 py-5 [scrollbar-width:thin] lg:flex xl:px-3"
        >
          {groups.map((group, index) => (
            <div key={group.items[0].to}>
              <div id={`settings-group-${index}`} className="mb-1 px-2.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                {group.label}
              </div>
              <ul aria-labelledby={`settings-group-${index}`} className="flex flex-col gap-0.5">
                {group.items.map(({ to, label, icon: Icon }) => (
                  <li key={to}>
                    <NavLink
                      to={to}
                      className="flex min-h-9 scroll-my-1 items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:bg-accent aria-[current=page]:font-semibold aria-[current=page]:text-accent-foreground pointer-coarse:min-h-11"
                    >
                      <Icon aria-hidden="true" className="size-4 shrink-0" />
                      <span className="min-w-0 [overflow-wrap:anywhere]">{label}</span>
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </nav>
      <section
        aria-label="Settings panel"
        className="min-w-0 flex-1 px-4 py-5 sm:p-6 xl:p-8"
      >
        <Outlet />
      </section>
    </div>
  );
}
