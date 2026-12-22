import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { api, fetchAllPages, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { refreshQueries } from "@/lib/refresh-queries";

type Schema = components["schemas"];
const tiersKey = ["admin", "quota-tiers"] as const;
const accountsKey = ["admin", "quota-accounts"] as const;
const operationsKey = ["admin", "quota-operations"] as const;
const ledgerKey = ["admin", "quota-ledger"] as const;

/** Member search, target pickers and rate grouping all operate on complete lists. */
export function useQuotaConsole(enabled: boolean) {
  const summary = useQuery({
    enabled,
    queryKey: ["admin", "quota-summary"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/admin/quota-summary", { signal })),
  });
  const tiers = useQuery({
    enabled,
    queryKey: tiersKey,
    queryFn: ({ signal }) => fetchAllPages<Schema["QuotaTierOut"]>((page) =>
      api.GET("/api/admin/quota-tiers", { signal, params: { query: { page, page_size: 100 } } })),
  });
  const accounts = useQuery({
    enabled,
    queryKey: accountsKey,
    queryFn: ({ signal }) => fetchAllPages<Schema["QuotaAccountOut"]>((page) =>
      api.GET("/api/admin/quota-accounts", { signal, params: { query: { page, page_size: 100 } } })),
  });
  const rates = useQuery({
    enabled,
    queryKey: ["admin", "llm-rates"],
    queryFn: ({ signal }) => fetchAllPages<Schema["LlmRateOut"]>((page) =>
      api.GET("/api/admin/llm-rates", { signal, params: { query: { page, page_size: 100 } } })),
  });
  // This card explicitly summarizes recent operations, not the lifetime ledger.
  const operations = useQuery({
    enabled,
    queryKey: operationsKey,
    queryFn: ({ signal }) => unwrap(api.GET("/api/admin/quota-operations", {
      signal, params: { query: { page_size: 100 } },
    })),
  });
  return { summary, tiers, accounts, rates, operations };
}

export function refreshQuotaBalances(client: QueryClient) {
  return refreshQueries(client, accountsKey, tiersKey, ledgerKey, ["account"]);
}

/** The current mutation owns the preview. Resetting detaches an obsolete request
 * so a late response cannot authorize the edited form. Retry the same receipt
 * after a lost response, even if the first commit reached the server. */
export function useQuotaOperation() {
  const client = useQueryClient();
  const preview = useMutation({
    mutationFn: async (body: Schema["QuotaOperationPreviewCreate"]) => {
      const result = await unwrap(api.POST("/api/admin/quota-operation-previews", { body }));
      return { ...result, idempotencyKey: crypto.randomUUID() };
    },
  });
  const commit = useMutation({
    mutationFn: (reason: string) => {
      if (!preview.data) throw new Error("Preview required");
      return unwrap(api.POST("/api/admin/quota-operations", {
        body: { previewId: preview.data.id, reason: reason.trim(), idempotencyKey: preview.data.idempotencyKey },
      }));
    },
    onSuccess: async () => {
      preview.reset();
      await Promise.all([refreshQuotaBalances(client), refreshQueries(client, operationsKey)]);
    },
  });
  return { preview, commit };
}
