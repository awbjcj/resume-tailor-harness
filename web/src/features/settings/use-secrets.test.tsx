import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { server } from "@/test/server";
import { withQueryClient } from "@/test/utils";
import { useModelCatalog } from "./use-model-catalog";
import { useSetupStatus } from "./use-setup-status";
import { useSaveSecrets } from "./use-secrets";

describe("useSaveSecrets", () => {
  it("restarts uncached catalog and setup reads that began before saving the key", async () => {
    let release!: () => void;
    const pending = new Promise<void>((resolve) => { release = resolve; });
    let initialReads = 0;
    let hasKey = false;
    async function readKey() {
      const snapshot = hasKey;
      if (!snapshot) {
        initialReads++;
        await pending;
      }
      return snapshot;
    }
    server.use(
      http.get("/api/config/models/catalog", async () => HttpResponse.json([{ provider: "openai", hasKey: await readKey() }])),
      http.get("/api/setup/status", async () => HttpResponse.json({ secrets: { anyLlmKey: await readKey() } })),
      http.put("/api/secrets", () => {
        hasKey = true;
        return HttpResponse.json([{ key: "openaiApiKey", isSet: true }]);
      }),
    );
    const { result } = renderHook(() => ({
      catalog: useModelCatalog(),
      setup: useSetupStatus(),
      save: useSaveSecrets(),
    }), { wrapper: withQueryClient });

    await waitFor(() => expect(initialReads).toBe(2));
    await act(() => result.current.save.mutateAsync({ openaiApiKey: "test-key" }));
    release();
    await waitFor(() => {
      expect(result.current.catalog.data?.[0].hasKey).toBe(true);
      expect(result.current.setup.data?.secrets.anyLlmKey).toBe(true);
    });
  });

  it("refreshes setup, the model catalog and Gmail after credentials change", async () => {
    server.use(
      http.put("/api/secrets", () =>
        HttpResponse.json([{ key: "openaiApiKey", isSet: true, hint: "1234" }]),
      ),
    );
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const affected = ["setup-provider", "setup-status", "model-catalog", "gmail-status"];
    for (const key of affected) queryClient.setQueryData([key], {});
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useSaveSecrets(), { wrapper });

    await act(() => result.current.mutateAsync({ openaiApiKey: "sk-openai-1234" }));

    for (const key of affected) expect(queryClient.getQueryState([key])?.isInvalidated).toBe(true);
  });
});
