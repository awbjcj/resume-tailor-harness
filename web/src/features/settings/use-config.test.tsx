import { useQueryClient } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import { server } from "@/test/server";
import { withQueryClient } from "@/test/utils";
import { useConfig, useSaveConfig } from "./use-config";

const initial = {
  fitThreshold: 40,
  staleDays: 60,
  retentionDays: 30,
  enableRejected: true,
  enableLowFit: true,
  enableStale: true,
};

describe("useConfig", () => {
  it("refreshes setup provider selection after saving model tiers", async () => {
    server.use(http.put("/api/config/models", async ({ request }) => HttpResponse.json(await request.json())));
    const { result } = renderHook(() => ({
      client: useQueryClient(),
      save: useSaveConfig("/api/config/models"),
    }), { wrapper: withQueryClient });
    const { client, save } = result.current;
    client.setQueryData(["setup-provider"], { selectedProvider: "anthropic" });
    await act(() => save.mutateAsync({
      cheapModel: "openai:gpt-6-luna", midModel: "openai:gpt-6.2-sol", premiumModel: "openai:gpt-6.3-astra",
    }));
    expect(client.getQueryState(["setup-provider"])?.isInvalidated).toBe(true);
  });

  it("keeps the echoed save when an older config refresh completes later", async () => {
    let release!: () => void;
    const waiting = new Promise<void>((resolve) => { release = resolve; });
    server.use(
      http.get("/api/config/prune", () => HttpResponse.json(initial), { once: true }),
      http.get("/api/config/prune", async () => {
        await waiting;
        return HttpResponse.json(initial);
      }),
      http.put("/api/config/prune", async ({ request }) => HttpResponse.json(await request.json())),
    );

    const { result } = renderHook(() => ({
      query: useConfig("/api/config/prune"),
      save: useSaveConfig("/api/config/prune"),
    }), { wrapper: withQueryClient });
    await waitFor(() => expect(result.current.query.data).toEqual(initial));
    const edited = { ...initial, fitThreshold: 55, enableRejected: false };
    await act(async () => {
      const refresh = result.current.query.refetch();
      const saved = await result.current.save.mutateAsync(edited);
      release();
      await refresh;
      expect(saved).toEqual(edited);
    });
    await waitFor(() => expect(result.current.query.data).toEqual(edited));
  });
});
