import { useQuery } from "@tanstack/react-query";

import { api, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export type ProviderModelCatalog = components["schemas"]["ProviderModelCatalog"];

export function useModelCatalog() {
  return useQuery({
    queryKey: ["model-catalog"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/config/models/catalog", { signal })),
  });
}
