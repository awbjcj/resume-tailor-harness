import { NavLink, Outlet, useLocation } from "react-router-dom";
import { lazy, Suspense, useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import {
  BarChart3,
  BookOpen,
  Briefcase,
  ChevronRight,
  GitBranch,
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

const SECTIONS = [
  ...NAV_GROUPS,
  { labelKey: "nav.workspace", items: [...WORKSPACE_ITEMS, ...ADMIN_ITEMS] },
] as const;

function SectionName({ pathname }: { pathname: string }) {
  const { t } = useTranslation();
  for (const group of SECTIONS) {
    const item = group.items.find(({ to, end }) =>
      pathname === to || (!end && pathname.startsWith(`${to}/`)),
    );
    if (!item) continue;
    return (
      <div className="hidden min-w-0 items-center gap-2 text-sm font-medium @min-[26rem]/shell:flex">
        {group.labelKey && (
          <span className="hidden items-center gap-2 text-muted-foreground @xl/shell:flex">
            {t(group.labelKey)}
            <ChevronRight className="size-3.5" aria-hidden="true" />
          </span>
        )}
        <span className="truncate">{t(item.labelKey)}</span>
      </div>
    );
  }
  return null;
}

function NavMenuItem({ item, badge }: { item: NavItem; badge?: number }) {
  const { t } = useTranslation();
  // base-ui render prop keeps a single interactive element (the NavLink);
  // NavLink sets aria-current="page" when active.
  const badged = Boolean(badge);
  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        className={cn(
          "h-auto min-h-11 gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors duration-150 md:min-h-9.5 [&_svg]:size-[1.125rem] [&>span:last-child]:whitespace-normal",
          badged && "pr-9",
        )}
        render={
          <NavLink to={item.to} end={item.end}>
            <item.icon className="size-4" aria-hidden="true" />
            <span className="wrap-anywhere">{t(item.labelKey)}</span>
          </NavLink>
        }
      />
      {badged ? (
        <SidebarMenuBadge className="top-1/2! -translate-y-1/2 bg-sidebar-primary text-sidebar-primary-foreground">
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
    mobileFinalFocus={() => {
      if (!navigated.current) return true;
      // Returning the landmark lets the dialog pick its first tabbable child.
      // Focus it directly after the drawer closes, even on a slow route change.
      document.getElementById("main-content")?.focus({ preventScroll: true });
      return false;
    }}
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
          <SidebarHeader className="min-h-16 flex-row items-center gap-3 border-b border-sidebar-border px-5 py-2 max-md:pe-14">
            <div className="grid size-9 shrink-0 place-items-center rounded-xl bg-sidebar-primary text-sidebar-primary-foreground">
              <GitBranch className="size-5" aria-hidden="true" />
            </div>
            <div className="min-w-0 wrap-anywhere leading-tight">
              <div className="text-base font-bold tracking-tight text-foreground">{t("auth.brandName")}</div>
              <div className="mt-0.5 text-xs font-medium tracking-wide text-muted-foreground">{t("auth.brandSuffix")}</div>
            </div>
          </SidebarHeader>
          <SidebarContent className="gap-3 px-3 py-4">
            {SECTIONS.map((group) => (
              <SidebarGroup
                key={group.labelKey ?? "home"}
                className={cn("p-0", group.labelKey === "nav.workspace" && "mt-auto border-t border-sidebar-border pt-3")}
              >
                {group.labelKey && (
                  <SidebarGroupLabel className="h-7 px-3 text-xs font-semibold tracking-[0.07em] text-muted-foreground uppercase">
                    {t(group.labelKey)}
                  </SidebarGroupLabel>
                )}
                <SidebarGroupContent>
                  <SidebarMenu className="gap-0.5">
                    {group.items.map((item) => me.data?.role !== "admin" && ADMIN_ITEMS.includes(item) ? null : (
                      <NavMenuItem key={item.to} item={item} badge={navBadges[item.to]} />
                    ))}
                  </SidebarMenu>
                </SidebarGroupContent>
              </SidebarGroup>
            ))}
          </SidebarContent>
        </nav>
      </WorkspaceSidebar>
      <SidebarInset className="@container/shell">
        <header ref={chrome} className="app-chrome sticky top-0 z-10 grid min-h-14 min-w-0 grid-cols-[auto_minmax(0,1fr)_auto] items-center border-b bg-card px-3 @xl/shell:min-h-16 @xl/shell:px-4">
          <SidebarTrigger className="col-start-1 row-start-1 me-1 size-11 text-muted-foreground @xl/shell:me-2 @xl/shell:size-9 [&_svg]:size-[1.125rem]" />
          {showDiscoveryActions ? <RunActions /> : <SectionName pathname={pathname} />}
          <div className="col-start-3 row-start-1 flex items-center gap-0.5 text-muted-foreground @xl/shell:gap-1">
            <NotificationsBell />
            <LanguageSwitcher persist />
            <ThemeToggle />
            <LogoutButton />
          </div>
        </header>
        <RunPanel />
        <ActiveInterviewBanner />
        {gmailRunId && <Suspense fallback={null}><GmailSyncApproval runId={gmailRunId} /></Suspense>}
        <main
          ref={main}
          id="main-content"
          tabIndex={-1}
          className="min-w-0 flex-1 scroll-mt-(--app-chrome-height) px-4 py-5 outline-none @xl/shell:px-6 @xl/shell:py-6 @5xl/shell:px-8 @5xl/shell:py-8 @7xl/shell:px-10"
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
