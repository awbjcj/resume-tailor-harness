import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { PROVIDER_QUERIES } from "@/features/settings/query-invalidation";
import { refreshQueries } from "@/lib/refresh-queries";
import { api, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export const adminRoutingKey = ["admin", "routing"] as const;

export function useAdminRouting(enabled = true) {
  return useQuery({
    queryKey: adminRoutingKey,
    queryFn: ({ signal }) => unwrap(api.GET("/api/admin/routing", { signal })),
    enabled,
  });
}

export function useSaveAdminRouting() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: components["schemas"]["RoutingUpdate"]) =>
      unwrap(api.PUT("/api/admin/routing", { body })),
    onSuccess: async (data) => {
      await queryClient.cancelQueries({ queryKey: adminRoutingKey });
      queryClient.setQueryData(adminRoutingKey, data);
      void refreshQueries(queryClient, ...PROVIDER_QUERIES);
    },
  });
}
