import type { QueryClient, QueryKey } from "@tanstack/react-query";

export const PROVIDER_QUERIES = [
  ["setup-provider"], ["setup-status"], ["model-catalog"], ["config", "/api/config/models"],
] as const;

/** Invalidation alone can reuse a pending first load with pre-save data. */
export function refreshSettingsQueries(client: QueryClient, ...keys: QueryKey[]) {
  return Promise.all(keys.map(async (queryKey) => {
    await client.cancelQueries({ queryKey });
    await client.invalidateQueries({ queryKey });
  }));
}
