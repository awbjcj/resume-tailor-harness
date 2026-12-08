import { NavLink, Outlet, useLocation } from "react-router-dom";
import { lazy, Suspense, useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import {
  BarChart3,
  BookOpen,
  Briefcase,
  Inbox,
  Kanban,
  LayoutDashboard,
  MessageCircleMore,
  MessagesSquare,
  Settings,
  CircleUserRound,
  ShieldCheck,
  Banknote,
  Network,
  Rows3,
  Compass,
  Sparkles,
  Target,
  UserRound,
  type LucideIcon,
} from "lucide-react";

import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";
import { RunActions } from "@/features/runs/RunActions";
import { ActiveInterviewBanner } from "@/features/interview/ActiveInterviewBanner";
import { useInterviewSessions } from "@/features/interview/use-interview";
import { RunPanel } from "@/features/runs/RunPanel";
import { useRehydrateRuns } from "@/features/runs/use-rehydrate-runs";
import { useRunCompletionEffects } from "@/features/runs/use-run-completion-effects";
import { ThemeToggle } from "@/components/ThemeToggle";
import { LanguageSwitcher } from "@/components/LanguageSwitcher";
import { NotificationsBell } from "@/features/notifications/NotificationsBell";
import { useRunStore } from "@/lib/runs/store";
import { LogoutButton } from "@/features/auth/LogoutButton";
import { useMe } from "@/features/auth/AuthGate";
import { UnsavedChangesProvider } from "@/components/UnsavedChangesProvider";

const GmailSyncApproval = lazy(() => import("@/features/notifications/GmailSyncApproval")
  .then((module) => ({ default: module.GmailSyncApproval })));

type NavLabelKey =
  | "nav.dashboard"
  | "nav.profile"
  | "nav.profileCoach"
  | "nav.mockInterviews"
  | "nav.careerLab"
  | "nav.discoveryScout"
  | "nav.triage"
  | "nav.shortlist"
  | "nav.pipeline"
  | "nav.matchGap"
  | "nav.learningRoadmaps"
  | "nav.applications"
  | "nav.analytics"
  | "nav.settings"
  | "nav.account"
  | "nav.admin"
  | "nav.costQuotas"
  | "nav.providerRouting";
type NavGroupKey = "nav.prepare" | "nav.findAndTailor" | "nav.insight";
type NavItem = { to: string; labelKey: NavLabelKey; end?: boolean; icon: LucideIcon };

// The main nav mirrors the job-hunting arc: prepare your profile, work the
// funnel in its true order (new jobs → picks → tailoring), then analyse.
// Dashboard stands alone as the home/overview.
const NAV_GROUPS: { labelKey?: NavGroupKey; items: NavItem[] }[] = [
  {
    items: [{ to: "/", labelKey: "nav.dashboard", end: true, icon: LayoutDashboard }],
  },
  {
    labelKey: "nav.prepare",
    items: [
      { to: "/profile", labelKey: "nav.profile", icon: UserRound },
      { to: "/coach", labelKey: "nav.profileCoach", icon: MessageCircleMore },
      { to: "/interview", labelKey: "nav.mockInterviews", icon: MessagesSquare },
      { to: "/career-lab", labelKey: "nav.careerLab", icon: Sparkles },
    ],
  },
  {
    labelKey: "nav.findAndTailor",
    items: [
      { to: "/scout", labelKey: "nav.discoveryScout", icon: Compass },
      { to: "/triage", labelKey: "nav.triage", icon: Inbox },
      { to: "/shortlist", labelKey: "nav.shortlist", icon: Briefcase },
      { to: "/pipeline", labelKey: "nav.pipeline", icon: Kanban },
    ],
  },
  {
    labelKey: "nav.insight",
    items: [
      { to: "/match-gap", labelKey: "nav.matchGap", icon: Target },
      { to: "/learning-roadmaps", labelKey: "nav.learningRoadmaps", icon: BookOpen },
      { to: "/applications", labelKey: "nav.applications", icon: Rows3 },
      { to: "/analytics", labelKey: "nav.analytics", icon: BarChart3 },
    ],
  },
];

const WORKSPACE_ITEMS: NavItem[] = [
  { to: "/settings", labelKey: "nav.settings", icon: Settings },
  { to: "/account", labelKey: "nav.account", icon: CircleUserRound },
];

const ADMIN_ITEMS: NavItem[] = [
  { to: "/admin", labelKey: "nav.admin", end: true, icon: ShieldCheck },
  { to: "/admin/quotas", labelKey: "nav.costQuotas", icon: Banknote },
  { to: "/admin/routing", labelKey: "nav.providerRouting", icon: Network },
];

function NavMenuItem({ item, badge }: { item: NavItem; badge?: number }) {
  const { t } = useTranslation();
  // base-ui render prop keeps a single interactive element (the NavLink);
  // NavLink sets aria-current="page" when active.
  const badged = Boolean(badge);
  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        className={cn(
          "h-10 rounded-lg px-3 text-[0.95rem] transition-[background-color,color,box-shadow] duration-150 ease-out-strong",
          badged && "pr-9",
        )}
        render={
          <NavLink to={item.to} end={item.end}>
            <item.icon className="size-4" aria-hidden="true" />
            <span>{t(item.labelKey)}</span>
          </NavLink>
        }
      />
      {badged ? (
        // The badge's own `peer-data-[size=default]:top-1.5` assumes an h-8
        // button; ours is h-10, so centre it — `!` is needed to outrank that
        // higher-specificity variant.
        <SidebarMenuBadge className="top-1/2! -translate-y-1/2 bg-primary/15 text-primary">
          {badge}
          <span className="sr-only"> {t("nav.inProgress")}</span>
        </SidebarMenuBadge>
      ) : null}
    </SidebarMenuItem>
  );
}

function WorkspaceSidebar({ children }: { children: ReactNode }) {
  const { key } = useLocation();
  const { openMobile, setOpenMobile } = useSidebar();
  const openedAt = useRef(key);

  const navigated = useRef(false);
  useEffect(() => {
    if (!openMobile) {
      openedAt.current = key;
    } else if (openedAt.current !== key) {
      navigated.current = true;
      setOpenMobile(false);
    } else {
      navigated.current = false;
    }
  }, [key, openMobile, setOpenMobile]);

  // Capture the entry when opening. A successful navigation (including Back)
  // dismisses the drawer, while a blocked navigation leaves its context intact.
  return <Sidebar
    className="border-r border-sidebar-border/80 bg-sidebar"
    mobileFinalFocus={() => navigated.current ? document.getElementById("main-content") : true}
  >{children}</Sidebar>;
}

export function AppLayout() {
  const gmailRunId = useRunStore((state) => Object.values(state.runs).find(
    (run) => run.kind === "gmailSync" && run.status === "running",
  )?.runId);
  const { t } = useTranslation();
  // Registered before the first reconciliation so a completion recovered on
  // load cannot be dispatched to an empty listener set.
  useRunCompletionEffects();
  useRehydrateRuns();
  const me = useMe();
  const { pathname, hash } = useLocation();
  const showDiscoveryActions = ["/", "/scout", "/triage", "/shortlist", "/pipeline", "/match-gap", "/applications"].includes(pathname);
  const chrome = useRef<HTMLElement>(null);
  const main = useRef<HTMLElement>(null);
  const previousPath = useRef<string | null>(null);
  useEffect(() => {
    const navigated = previousPath.current !== null && previousPath.current !== pathname;
    previousPath.current = pathname;
    if (hash) return;
    window.scrollTo(0, 0);
    if (navigated) main.current?.focus({ preventScroll: true });
  }, [pathname, hash]);
  useLayoutEffect(() => {
    const header = chrome.current;
    if (!header) return;
    const measure = () => header.parentElement?.style.setProperty("--app-chrome-height", `${header.getBoundingClientRect().height}px`);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(header);
    return () => observer.disconnect();
  }, []);
  // Shares the cached query the interview banner already runs, so the nav count
  // costs no extra request.
  const interviewSessions = useInterviewSessions();
  const navBadges: Record<string, number> = {
    "/interview": (interviewSessions.data?.sessions ?? []).filter(
      (session) => session.status === "active",
    ).length,
  };
  return (
    <UnsavedChangesProvider>
    <SidebarProvider className="command-shell">
      <a
        href="#main-content"
        className="fixed left-4 top-3 z-50 -translate-y-20 rounded-md bg-foreground px-4 py-2 text-sm font-semibold text-background shadow-lg focus:translate-y-0"
      >
        {t("shell.skipToMain")}
      </a>
      <WorkspaceSidebar>
        <nav aria-label={t("shell.navigation")} className="command-panel flex min-h-0 flex-1 flex-col">
          <SidebarHeader className="border-b border-sidebar-border/70 p-5 max-md:pe-14">
            <div className="text-lg font-semibold leading-tight tracking-[-0.025em]">
              Résumé Tailor Harness
            </div>

          </SidebarHeader>
          <SidebarContent className="py-2">
            {NAV_GROUPS.map((group, i) => (
              <SidebarGroup key={group.labelKey ?? `group-${i}`} className="px-3">
                {group.labelKey && (
                  <SidebarGroupLabel className="px-3 text-xs font-semibold tracking-wide text-muted-foreground">
                    {t(group.labelKey)}
                  </SidebarGroupLabel>
                )}
                <SidebarGroupContent>
                  <SidebarMenu className="gap-1">
                    {group.items.map((item) => (
                      <NavMenuItem key={item.to} item={item} badge={navBadges[item.to]} />
                    ))}
                  </SidebarMenu>
                </SidebarGroupContent>
              </SidebarGroup>
            ))}
            <SidebarGroup className="mt-auto px-3">
              <SidebarGroupLabel className="px-3 text-xs font-semibold tracking-wide text-muted-foreground">
                {t("nav.workspace")}
              </SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu className="gap-1">
                  {WORKSPACE_ITEMS.map((item) => (
                    <NavMenuItem key={item.to} item={item} />
                  ))}
                  {me.data?.role === "admin"
                    ? ADMIN_ITEMS.map((item) => (
                        <NavMenuItem key={item.to} item={item} />
                      ))
                    : null}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          </SidebarContent>
        </nav>
      </WorkspaceSidebar>
      <SidebarInset className="@container/shell">
        {/* `app-chrome` is the hook that makes this translucent layer become an
            opaque surface under prefers-reduced-transparency / prefers-contrast
            (see index.css) — blur is a material here, not decoration. */}
        <header ref={chrome} className="app-chrome sticky top-0 z-10 grid min-w-0 border-b bg-background/95 backdrop-blur-md @4xl/shell:grid-cols-[minmax(0,1fr)_auto] @4xl/shell:items-center">
          <div className="flex min-h-14 min-w-0 flex-wrap items-center gap-3 px-[clamp(1rem,3vw,2.5rem)] py-2 @4xl/shell:col-start-2 @4xl/shell:row-start-1 @4xl/shell:pl-2">
            <SidebarTrigger className="md:hidden" />
            <div className="ml-auto flex max-w-full flex-wrap items-center gap-1">
              <NotificationsBell />
              <LanguageSwitcher persist />
              <ThemeToggle />
              <LogoutButton />
            </div>
          </div>
          {showDiscoveryActions && <div className="shell-action-rail min-w-0 border-t border-border/70 px-[clamp(1rem,3vw,2.5rem)] py-2 @4xl/shell:col-start-1 @4xl/shell:row-start-1 @4xl/shell:border-0 @4xl/shell:pr-2">
            <RunActions className="w-max flex-nowrap justify-start" />
          </div>}
        </header>
        <RunPanel />
        <ActiveInterviewBanner />
        {gmailRunId && <Suspense fallback={null}><GmailSyncApproval runId={gmailRunId} /></Suspense>}
        <main
          ref={main}
          id="main-content"
          tabIndex={-1}
          className="flex-1 scroll-mt-28 px-[clamp(1rem,3vw,2.5rem)] py-5 outline-none sm:py-6"
        >
          <div className="mx-auto w-full max-w-[1680px]">
            <Outlet />
          </div>
        </main>
      </SidebarInset>
    </SidebarProvider>
    </UnsavedChangesProvider>
  );
}
