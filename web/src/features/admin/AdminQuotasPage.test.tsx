import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { axe } from "vitest-axe";
import { beforeEach, describe, expect, it } from "vitest";

import { changeLanguage } from "@/i18n";
import { server } from "@/test/server";
import { AdminQuotasPage } from "./AdminQuotasPage";

const page = (data: unknown[]) => ({
  data,
  pagination: { page: 1, pageSize: 100, totalItems: data.length, totalPages: 1 },
});

const paginatedPage = (data: unknown[], pageNumber: number, totalItems: number, totalPages: number) => ({
  data,
  pagination: { page: pageNumber, pageSize: 100, totalItems, totalPages },
});

const previewBodies: Array<Record<string, unknown>> = [];
const tierBodies: Array<Record<string, unknown>> = [];
const tierPatches: Array<{ tierId: string; body: Record<string, unknown> }> = [];

const RATE_CARDS = [
  {
    id: "openai-sol-current",
    provider: "openai",
    model: "gpt-5.6-sol",
    contextMinTokens: 0,
    contextMaxTokens: null,
    inputMicrosPerMillion: 4_000_000,
    cacheReadMicrosPerMillion: 400_000,
    cacheWriteMicrosPerMillion: 5_000_000,
    outputMicrosPerMillion: 20_000_000,
    toolMicrosPerUnit: 10_000,
    ratePeriod: null,
    effectiveFrom: "2026-08-27T00:00:00Z",
    effectiveTo: null,
    sourceUrl: "https://developers.openai.com/api/docs/models/gpt-5.6-sol",
  },
  {
    id: "openai-sol-historical",
    provider: "openai",
    model: "gpt-5.6-sol",
    contextMinTokens: 0,
    contextMaxTokens: null,
    inputMicrosPerMillion: 3_500_000,
    cacheReadMicrosPerMillion: 350_000,
    cacheWriteMicrosPerMillion: 4_000_000,
    outputMicrosPerMillion: 18_000_000,
    toolMicrosPerUnit: 10_000,
    ratePeriod: null,
    effectiveFrom: "2026-08-01T00:00:00Z",
    effectiveTo: "2026-08-27T00:00:00Z",
    sourceUrl: "https://developers.openai.com/api/docs/models/gpt-5.6-sol",
  },
  {
    id: "deepseek-flash-off-peak",
    provider: "deepseek",
    model: "deepseek-v4-flash",
    contextMinTokens: 0,
    contextMaxTokens: null,
    inputMicrosPerMillion: 220_000,
    cacheReadMicrosPerMillion: 7_000,
    cacheWriteMicrosPerMillion: null,
    outputMicrosPerMillion: 660_000,
    toolMicrosPerUnit: null,
    ratePeriod: "off_peak",
    effectiveFrom: "2026-08-16T16:00:00Z",
    effectiveTo: null,
    sourceUrl: "https://api-docs.deepseek.com/quick_start/pricing",
  },
];

const ALICE_ACCOUNT = {
  userId: "alice0000000",
  username: "alice",
  disabled: false,
  tierId: "FREE",
  allowanceMicros: 1000000,
  overrideMicros: null,
  spentMicros: 250000,
  recurringRemainingMicros: 750000,
  creditBalanceMicros: 50000,
  remainingMicros: 800000,
  overageMicros: 0,
  periodStart: "2026-07-30T00:00:00Z",
  periodEnd: "2026-08-06T00:00:00Z",
  status: "ACTIVE",
  sharedCostMicros: 250000,
  byokCostMicros: 40000,
  totalTokens: 12345,
};

const BOB_ACCOUNT = {
  ...ALICE_ACCOUNT,
  userId: "bob0000000",
  username: "bob",
  tierId: "TEAM",
};

const BOB_FREE_ACCOUNT = {
  ...BOB_ACCOUNT,
  tierId: "FREE",
};

function handlers() {
  return [
    http.get("/api/auth/me", () => HttpResponse.json({ username: "owner", role: "admin", authRequired: true, needsEmail: false, emailVerified: true, googleLinked: false })),
    http.get("/api/admin/quota-summary", () => HttpResponse.json({ monthlySpendMicros: 125000000, monthlyCapMicros: 500000000, remainingMicros: 375000000, unpricedCallCount: 2, nextResetAt: "2026-08-01T00:00:00Z" })),
    http.get("/api/admin/quota-tiers", () => HttpResponse.json(page([
      { id: "FREE", name: "Free", cycleUnit: "WEEK", cycleCount: 1, allowanceMicros: 1000000, isDefault: true, archivedAt: null, memberCount: 1, spendMicros: 250000 },
      { id: "TEAM", name: "Team", cycleUnit: "MONTH", cycleCount: 1, allowanceMicros: 5000000, isDefault: false, archivedAt: null, memberCount: 0, spendMicros: 0 },
    ]))),
    http.get("/api/admin/quota-accounts", () => HttpResponse.json(page([ALICE_ACCOUNT]))),
    http.get("/api/admin/quota-accounts/:userId/ledger", () => HttpResponse.json(page([]))),
    http.get("/api/admin/llm-rates", () => HttpResponse.json(page(RATE_CARDS))),
    http.get("/api/admin/quota-operations", () => HttpResponse.json(page([]))),
    http.post("/api/admin/quota-tiers", async ({ request }) => {
      const body = await request.json() as Record<string, unknown>;
      tierBodies.push(body);
      return HttpResponse.json({
        id: body.id,
        name: body.name,
        cycleUnit: body.cycleUnit,
        cycleCount: body.cycleCount,
        allowanceMicros: body.allowanceMicros,
        isDefault: false,
        archivedAt: null,
        memberCount: 0,
        spendMicros: 0,
      }, { status: 201 });
    }),
    http.patch("/api/admin/quota-tiers/:tierId", async ({ params, request }) => {
      const body = await request.json() as Record<string, unknown>;
      tierPatches.push({ tierId: String(params.tierId), body });
      return HttpResponse.json({
        id: params.tierId,
        name: body.name ?? "Free",
        cycleUnit: body.cycleUnit ?? "WEEK",
        cycleCount: body.cycleCount ?? 1,
        allowanceMicros: body.allowanceMicros ?? 1000000,
        isDefault: params.tierId === "FREE",
        archivedAt: null,
        memberCount: 0,
        spendMicros: 0,
      });
    }),
    http.post("/api/admin/quota-operation-previews", async ({ request }) => {
      const body = await request.json() as Record<string, unknown>;
      previewBodies.push(body);
      const targetType = body.targetType as string;
      return HttpResponse.json({
        id: `preview-${previewBodies.length}`,
        targetType,
        targetValue: body.targetValue ?? null,
        actionType: body.actionType,
        amountMicros: body.amountMicros,
        affectedCount: targetType === "ALL_MEMBERS" ? 1 : 1,
        totalEffectMicros: body.amountMicros ?? 0,
        expiresAt: "2026-07-30T12:15:00Z",
      }, { status: 201 });
    }),
  ];
}

function renderPage(...overrides: Parameters<typeof server.use>) {
  server.use(...overrides, ...handlers());
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter><AdminQuotasPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, client };
}

async function choose(user: ReturnType<typeof userEvent.setup>, triggerName: string, optionName: string | RegExp) {
  await user.click(screen.getByRole("combobox", { name: triggerName }));
  await user.click(await screen.findByRole("option", { name: optionName }));
}

function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((resolvePromise) => {
    resolve = resolvePromise;
  });
  return { promise, resolve };
}

beforeEach(() => {
  previewBodies.length = 0;
  tierBodies.length = 0;
  tierPatches.length = 0;
});

describe("AdminQuotasPage", () => {
  it("keeps member actions with members and sends canonical member and all-member targets", async () => {
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByRole("heading", { name: "Cost quotas" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View my usage" })).toHaveAttribute("href", "/account");
    expect(screen.getByText(/administrators are quota-exempt/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Member balance operation" })).toBeInTheDocument();

    await user.type(screen.getByRole("textbox", { name: "Search members" }), "missing");
    expect(screen.queryByRole("cell", { name: "alice" })).not.toBeInTheDocument();
    await user.clear(screen.getByRole("textbox", { name: "Search members" }));
    await user.click(screen.getByRole("button", { name: "Manage" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("persistent allowance override");
    await user.click(screen.getByRole("button", { name: "Close" }));

    await choose(user, "Target member", /alice · FREE/);
    expect(screen.getByRole("combobox", { name: "Target member" })).toHaveTextContent("alice");
    expect(screen.getByRole("combobox", { name: "Target member" })).not.toHaveTextContent("alice0000000");
    await user.type(screen.getByLabelText("Amount (USD)"), "1.00");
    await user.click(screen.getByRole("button", { name: "Preview impact" }));
    await waitFor(() => expect(previewBodies).toHaveLength(1));
    expect(previewBodies[0]).toEqual({
      targetType: "USER",
      targetValue: "alice0000000",
      actionType: "GRANT_CREDIT",
      amountMicros: 1000000,
    });

    await choose(user, "Target scope", "All members");
    await user.click(screen.getByRole("button", { name: "Preview impact" }));
    await waitFor(() => expect(previewBodies).toHaveLength(2));
    expect(previewBodies[1]).toEqual({
      targetType: "ALL_MEMBERS",
      actionType: "GRANT_CREDIT",
      amountMicros: 1000000,
    });
  });

  it("rejects an unrepresentable credit and retries the same preview only once", async () => {
    const user = userEvent.setup();
    const attempts: unknown[] = [];
    renderPage(
      http.post("/api/admin/quota-operations", async ({ request }) => {
        attempts.push(await request.json());
        if (attempts.length === 1) return HttpResponse.error();
        return HttpResponse.json({ id: "operation" }, { status: 201 });
      }),
    );
    await screen.findByRole("heading", { name: "Cost quotas" });
    await choose(user, "Target member", /alice · FREE/);
    const amount = screen.getByLabelText("Amount (USD)");
    for (const invalid of ["0.0000001", "0.0000009", "0x100", "1e8"]) {
      await user.type(amount, invalid);
      expect(screen.getByRole("button", { name: "Preview impact" })).toBeDisabled();
      expect(amount).toHaveAttribute("aria-invalid", "true");
      await user.clear(amount);
    }
    await user.type(amount, "1.25");
    await user.type(screen.getByLabelText("Reason for this operation"), "Recovery");
    await user.click(screen.getByRole("button", { name: "Preview impact" }));
    await user.click(await screen.findByRole("button", { name: "Confirm operation" }));
    await screen.findByText("Quota operation failed");
    await user.click(screen.getByRole("button", { name: "Confirm operation" }));
    await waitFor(() => expect(attempts).toHaveLength(2));
    expect(attempts[1]).toEqual(attempts[0]);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Confirm operation" })).toBeNull());
  });

  it.each(["amount", "member"])("does not authorize a stale preview after the %s changes", async (field) => {
    const user = userEvent.setup();
    const gate = deferred();
    let requestBody: Record<string, unknown> | undefined;
    const { client } = renderPage(
      http.get("/api/admin/quota-accounts", () => HttpResponse.json(page([ALICE_ACCOUNT, BOB_ACCOUNT]))),
      http.post("/api/admin/quota-operation-previews", async ({ request }) => {
        requestBody = await request.json() as Record<string, unknown>;
        await gate.promise;
        return HttpResponse.json({
          id: "stale-preview",
          targetType: requestBody.targetType,
          targetValue: requestBody.targetValue,
          actionType: requestBody.actionType,
          amountMicros: requestBody.amountMicros,
          affectedCount: 1,
          totalEffectMicros: requestBody.amountMicros,
          expiresAt: "2026-07-30T12:15:00Z",
        }, { status: 201 });
      }),
    );

    await screen.findByRole("heading", { name: "Cost quotas" });
    await choose(user, "Target member", /alice · FREE/);
    const amount = screen.getByLabelText("Amount (USD)");
    await user.type(amount, "1.00");
    await user.click(screen.getByRole("button", { name: "Preview impact" }));
    await waitFor(() => expect(requestBody).toEqual({
      targetType: "USER",
      targetValue: "alice0000000",
      actionType: "GRANT_CREDIT",
      amountMicros: 1000000,
    }));

    if (field === "amount") {
      await user.clear(amount);
      await user.type(amount, "2.00");
    } else {
      await choose(user, "Target member", /bob · TEAM/);
    }
    gate.resolve();

    await waitFor(() => {
      expect(client.isMutating()).toBe(0);
      expect(screen.getByRole("button", { name: "Preview impact" })).toBeEnabled();
      expect(screen.queryByRole("button", { name: "Confirm operation" })).not.toBeInTheDocument();
    });
  });

  it("keeps the current drawer open if a previous member's subscription finishes saving", async () => {
    const user = userEvent.setup();
    const gate = deferred();
    const { client } = renderPage(
      http.get("/api/admin/quota-accounts", () => HttpResponse.json(page([ALICE_ACCOUNT, BOB_ACCOUNT]))),
      http.post("/api/admin/quota-accounts/:userId/subscription", async () => {
        await gate.promise;
        return HttpResponse.json({ status: "ACTIVE" });
      }),
    );
    await screen.findByRole("heading", { name: "Cost quotas" });
    await user.click(within(screen.getByRole("row", { name: /alice/ })).getByRole("button", { name: "Manage" }));
    await user.selectOptions(await screen.findByLabelText("Subscription plan"), "TEAM");
    await user.type(screen.getByLabelText("Subscription change reason"), "Activate");
    await user.click(screen.getByRole("button", { name: "Apply subscription change" }));
    await waitFor(() => expect(client.isMutating()).toBe(1));
    await user.click(screen.getByRole("button", { name: "Close" }));
    await user.click(within(screen.getByRole("row", { name: /bob/ })).getByRole("button", { name: "Manage" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("bob");
    gate.resolve();
    await waitFor(() => expect(client.isMutating()).toBe(0));
    expect(screen.getByRole("dialog")).toHaveTextContent("bob");
  });

  it("distinguishes a failed ledger read from an empty ledger", async () => {
    const user = userEvent.setup();
    const { client } = renderPage(
      http.get("/api/admin/quota-accounts/:userId/ledger", () => HttpResponse.error()),
    );
    await user.click(await screen.findByRole("button", { name: "Manage" }));
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(await screen.findByText("Audit log unavailable")).toBeVisible();
    expect(screen.queryByText("No quota ledger entries yet.")).toBeNull();
  });

  it("resets unsaved member drafts when the drawer is closed and another member is managed", async () => {
    const user = userEvent.setup();
    renderPage(
      http.get("/api/admin/quota-accounts", () => HttpResponse.json(page([ALICE_ACCOUNT, BOB_FREE_ACCOUNT]))),
    );

    await screen.findByRole("heading", { name: "Cost quotas" });
    await user.click(within(screen.getByRole("row", { name: /alice/ })).getByRole("button", { name: "Manage" }));
    await screen.findByRole("dialog");
    await choose(user, "Assign member tier", /Team · TEAM/);
    await user.type(screen.getByLabelText("Allowance override (USD)"), "25.00");
    await user.type(screen.getByLabelText("Reason for this member change"), "alice draft");
    await user.click(screen.getByRole("button", { name: "Close" }));

    await user.click(within(screen.getByRole("row", { name: /bob/ })).getByRole("button", { name: "Manage" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("bob");
    expect(screen.getByRole("combobox", { name: "Assign member tier" })).toHaveTextContent("Keep FREE");
    expect(screen.getByRole("combobox", { name: "Assign member tier" })).not.toHaveTextContent("Team");
    expect(screen.getByLabelText("Allowance override (USD)")).toHaveValue("");
    expect(screen.getByLabelText("Reason for this member change")).toHaveValue("");
    expect(screen.getByRole("switch", { name: "Return to tier allowance" })).not.toBeChecked();
  });

  it("makes members and rate cards from later API pages reachable in the console", async () => {
    const user = userEvent.setup();
    const laterRate = {
      ...RATE_CARDS[0],
      id: "anthropic-sonnet",
      provider: "anthropic",
      model: "claude-4-sonnet",
      effectiveFrom: "2026-09-01T00:00:00Z",
      sourceUrl: "https://docs.anthropic.com/en/docs/about-claude/models",
    };
    renderPage(
      http.get("/api/admin/quota-accounts", ({ request }) => {
        const requestedPage = Number(new URL(request.url).searchParams.get("page") ?? "1");
        return HttpResponse.json(requestedPage === 2
          ? paginatedPage([BOB_ACCOUNT], 2, 2, 2)
          : paginatedPage([ALICE_ACCOUNT], 1, 2, 2));
      }),
      http.get("/api/admin/llm-rates", ({ request }) => {
        const requestedPage = Number(new URL(request.url).searchParams.get("page") ?? "1");
        return HttpResponse.json(requestedPage === 2
          ? paginatedPage([laterRate], 2, 2, 2)
          : paginatedPage([RATE_CARDS[0]], 1, 2, 2));
      }),
    );

    await screen.findByRole("heading", { name: "Cost quotas" });
    expect(await screen.findByRole("cell", { name: "bob" })).toBeInTheDocument();
    await choose(user, "Target member", /bob · TEAM/);
    expect(screen.getByRole("combobox", { name: "Target member" })).toHaveTextContent("bob");

    await user.click(screen.getByRole("tab", { name: "Rate cards" }));
    expect(await screen.findByText("claude-4-sonnet")).toBeInTheDocument();
  });

  it("creates a tier from the roster with an admin-supplied short ID", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("heading", { name: "Cost quotas" });

    await user.click(screen.getByRole("tab", { name: "Tiers" }));
    expect(await screen.findByRole("heading", { name: "Allowance tiers" })).toBeInTheDocument();
    // Every mutation carries its own reason; there is no shared reason field.
    expect(screen.queryByLabelText("Audit reason for the next tier action")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Tier name")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "New tier" }));
    await user.type(screen.getByLabelText("Tier name"), "Partner Team");
    // The short ID follows the name until it is edited.
    expect(screen.getByLabelText("Short ID")).toHaveValue("PARTNER_TEAM");
    await user.clear(screen.getByLabelText("Short ID"));
    await user.type(screen.getByLabelText("Short ID"), "partners");
    expect(screen.getByLabelText("Short ID")).toHaveValue("PARTNERS");
    await user.type(screen.getByLabelText("Reason for this new tier"), "new partner plan");
    await user.click(screen.getByRole("button", { name: "Create tier" }));
    await waitFor(() => expect(tierBodies).toHaveLength(1));
    expect(tierBodies[0]).toMatchObject({
      id: "PARTNERS",
      name: "Partner Team",
      cycleUnit: "MONTH",
      cycleCount: 1,
      allowanceMicros: null,
      reason: "new partner plan",
    });
  });

  it("edits a tier in place and refuses to archive the default tier", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("heading", { name: "Cost quotas" });
    await user.click(screen.getByRole("tab", { name: "Tiers" }));
    await screen.findByRole("heading", { name: "Allowance tiers" });

    await user.click(screen.getByRole("button", { name: "Edit Free tier" }));
    const editor = screen.getByLabelText("Tier name").closest<HTMLElement>("div.border-t");
    expect(editor).not.toBeNull();
    // The short ID is permanent, so it is a readout rather than an input here.
    expect(within(editor!).queryByRole("textbox", { name: "Short ID" })).not.toBeInTheDocument();
    // FREE is the default tier and cannot be archived.
    expect(within(editor!).queryByRole("button", { name: /Archive/ })).not.toBeInTheDocument();

    // The editor seeds from the tier it belongs to, so $1.00 is already there.
    expect(screen.getByLabelText("Allowance (USD)")).toHaveValue("1");
    await user.clear(screen.getByLabelText("Allowance (USD)"));
    await user.type(screen.getByLabelText("Allowance (USD)"), "2");
    await user.type(screen.getByLabelText("Reason for this tier change"), "raise the free allowance");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(tierPatches).toHaveLength(1));
    expect(tierPatches[0]).toEqual({
      tierId: "FREE",
      body: { reason: "raise the free allowance", allowanceMicros: 2000000 },
    });

    await user.click(screen.getByRole("button", { name: "Edit Team tier" }));
    expect(screen.getByRole("button", { name: /Archive tier/ })).toBeInTheDocument();
  });

  it("targets a tier balance operation with one inline audit reason", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("heading", { name: "Cost quotas" });

    await user.click(screen.getByRole("tab", { name: "Tiers" }));
    expect(await screen.findByRole("heading", { name: "Tier balance operation" })).toBeInTheDocument();
    expect(screen.getAllByLabelText("Reason for this operation")).toHaveLength(1);

    await choose(user, "Target tier", /Free · 1 members/);
    // The trigger shows the tier name, never the raw identifier.
    expect(screen.getByRole("combobox", { name: "Target tier" })).toHaveTextContent("Free");
    await user.type(screen.getByLabelText("Amount (USD)"), "2.50");
    await user.click(screen.getByRole("button", { name: "Preview impact" }));
    await waitFor(() => expect(previewBodies).toHaveLength(1));
    expect(previewBodies[0]).toEqual({
      targetType: "TIER",
      targetValue: "FREE",
      actionType: "GRANT_CREDIT",
      amountMicros: 2500000,
    });
  });

  it("groups model versions newest-first and ranks model groups by sortable columns", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("heading", { name: "Cost quotas" });

    await user.click(screen.getByRole("tab", { name: "Rate cards" }));
    expect(await screen.findByRole("heading", { name: "Effective rate cards" })).toBeInTheDocument();
    expect(screen.getByLabelText("Rate card color legend")).toHaveTextContent("Economical");
    expect(screen.getByLabelText("Rate card color legend")).toHaveTextContent("Premium");

    const table = screen.getByRole("table", { name: "Effective rate versions" });
    const solCell = within(table).getByText("gpt-5.6-sol").closest("td");
    expect(solCell).toHaveAttribute("rowspan", "2");
    expect(solCell).toHaveAttribute("data-rate-cost-band", "premium");
    expect(within(solCell!).getByText("Premium")).toBeInTheDocument();
    expect(solCell!.querySelector('span[aria-hidden="true"]')).toHaveClass("bg-ready");

    const solRows = table.querySelectorAll('tr[data-model="gpt-5.6-sol"]');
    expect(solRows).toHaveLength(2);
    expect(solRows[0]).toHaveAttribute("data-effective-from", "2026-08-27T00:00:00Z");
    expect(solRows[1]).toHaveAttribute("data-effective-from", "2026-08-01T00:00:00Z");
    expect(within(solRows[0] as HTMLElement).getByText("$4.00")).toBeInTheDocument();
    expect(within(solRows[0] as HTMLElement).getByText("$20.00")).toBeInTheDocument();

    const flashCell = within(table).getByText("deepseek-v4-flash").closest("td");
    expect(flashCell).toHaveAttribute("data-rate-cost-band", "economical");
    expect(within(flashCell!).getByText("Economical")).toBeInTheDocument();
    expect(flashCell!.querySelector('span[aria-hidden="true"]')).toHaveClass("bg-chart-2");

    await user.click(screen.getByRole("button", { name: "Input rate" }));
    const rankedModels = [...table.querySelectorAll("td[data-rate-cost-band] .font-mono")].map((node) => node.textContent);
    expect(rankedModels).toEqual(["deepseek-v4-flash", "gpt-5.6-sol"]);
  });

  it("localizes rate bands, statuses, periods, and sortable columns in Chinese", async () => {
    await changeLanguage("zh-CN");
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("tablist");

    await user.click(screen.getAllByRole("tab")[2]);
    expect(await screen.findAllByText("高级型")).not.toHaveLength(0);
    expect(screen.getAllByText("经济型")).not.toHaveLength(0);
    expect(screen.getAllByText(/^(已生效|待生效|历史版本)$/).length).toBeGreaterThan(0);
    expect(screen.getByText("非高峰时段")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "输入费率" })).toBeInTheDocument();
  });

  it("keeps optional cache and tool fields in the compact rate action row", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("heading", { name: "Cost quotas" });

    await user.click(screen.getByRole("tab", { name: "Rate cards" }));
    await user.click(screen.getByRole("switch", { name: "Optional cache, audio and tool rates" }));

    const row = screen.getByTestId("rate-options-row");
    expect(within(row).getByLabelText("Cache read (USD / 1M)")).toBeInTheDocument();
    expect(within(row).getByLabelText("Cache write (USD / 1M)")).toBeInTheDocument();
    expect(within(row).getByLabelText("Tool fee (USD / unit)")).toBeInTheDocument();
    expect(within(row).getByLabelText("Audio input (USD / minute)")).toBeInTheDocument();
    expect(within(row).getByLabelText("Reason for this rate version")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Create immutable version" })).toBeInTheDocument();
  });

  it("shows duration-priced transcription in dollars per minute", async () => {
    renderPage(http.get("/api/admin/llm-rates", () => HttpResponse.json(page([
      { ...RATE_CARDS[0], id: "transcription", model: "gpt-transcribe", inputMicrosPerMillion: 0,
        outputMicrosPerMillion: 0, audioInputMicrosPerMinute: 4_500 },
    ]))));
    await screen.findByRole("heading", { name: "Cost quotas" });
    await userEvent.click(screen.getByRole("tab", { name: "Rate cards" }));
    expect(await screen.findByText("$0.0045 / minute")).toBeInTheDocument();
    expect(screen.getByText("Audio duration")).toBeInTheDocument();
  });

  it("has no automated accessibility violations in the default console", async () => {
    const { container } = renderPage();
    expect(await screen.findByRole("heading", { name: "Cost quotas" })).toBeInTheDocument();
    const results = await axe(container);
    expect(results.violations).toEqual([]);
  });
});
