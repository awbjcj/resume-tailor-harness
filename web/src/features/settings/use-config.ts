import { useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, unwrap } from "@/lib/api/client";
import type { paths } from "@/lib/api/schema";
import { refreshSettingsQueries } from "./query-invalidation";

export const SEARCH_LOCATION_NORMALIZATION_KEY = ["search-location-normalization"] as const;

export function useSearchLocationNormalizationPending() {
  return useIsMutating({ mutationKey: SEARCH_LOCATION_NORMALIZATION_KEY }) > 0;
}

export type ConfigPath =
  | "/api/config/application-profile"
  | "/api/config/search"
  | "/api/config/review"
  | "/api/config/review-deep"
  | "/api/config/prune"
  | "/api/config/render"
  | "/api/config/style-guide"
  | "/api/config/profile"
  | "/api/config/models";

type GetBody<P extends ConfigPath> =
  paths[P]["get"]["responses"][200]["content"]["application/json"];

export function useConfig<P extends ConfigPath>(path: P) {
  return useQuery({
    queryKey: ["config", path],
    queryFn: ({ signal }) => unwrap(api.GET(path, { signal } as never)) as Promise<GetBody<P>>,
  });
}

export function useSaveConfig<P extends ConfigPath>(path: P) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: GetBody<P>) =>
      unwrap(api.PUT(path, { body } as never)) as Promise<GetBody<P>>,
    onSuccess: async (saved) => {
      // A background GET started before the PUT must not undo the saved draft.
      const queryKey = ["config", path];
      await qc.cancelQueries({ queryKey });
      qc.setQueryData(queryKey, saved);
      if (path === "/api/config/models") void refreshSettingsQueries(qc, ["setup-provider"]);
      await refreshSettingsQueries(qc, ["setup-status"]);
      toast.success("Saved");
    },
    onError: (err: Error) => toast.error(err.message),
  });
}
