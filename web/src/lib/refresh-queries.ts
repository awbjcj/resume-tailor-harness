import type { QueryClient, QueryKey } from "@tanstack/react-query";

/** Invalidation alone can reuse a pending first load with pre-save data. */
export function refreshQueries(client: QueryClient, ...keys: QueryKey[]) {
  return Promise.all(keys.map(async (queryKey) => {
    await client.cancelQueries({ queryKey });
    await client.invalidateQueries({ queryKey });
  }));
}
