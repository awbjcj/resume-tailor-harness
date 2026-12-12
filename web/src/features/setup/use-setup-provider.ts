import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { PROVIDER_QUERIES, refreshSettingsQueries } from "@/features/settings/query-invalidation";
import { api, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export type SetupProvider = components["schemas"]["SetupProviderOut"];
export type SetupProviderUpdate = components["schemas"]["SetupProviderUpdate"];

const queryKey = ["setup-provider"];

export function useSetupProvider() {
  return useQuery({
    queryKey,
    queryFn: ({ signal }) => unwrap(api.GET("/api/setup/provider", { signal })),
  });
}

export function useSaveSetupProvider() {
  const client = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (body: SetupProviderUpdate) => unwrap(api.PUT("/api/setup/provider", { body })),
    onSuccess: () => {
      // The write is complete. Refresh dependent views without delaying the next step.
      void refreshSettingsQueries(client, ...PROVIDER_QUERIES, ["secrets"]);
    },
  });
}
