import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { refreshSettingsQueries } from "./query-invalidation";

export type SecretStatus = components["schemas"]["SecretStatus"];
export type SecretsPatch = components["schemas"]["SecretsUpdate"];

export function useSecrets() {
  return useQuery({
    queryKey: ["secrets"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/secrets", { signal })),
  });
}

export function useSaveSecrets() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SecretsPatch) => unwrap(api.PUT("/api/secrets", { body })),
    onSuccess: async (statuses) => {
      await qc.cancelQueries({ queryKey: ["secrets"] });
      qc.setQueryData(["secrets"], statuses);
      void refreshSettingsQueries(qc, ["setup-provider"], ["setup-status"], ["model-catalog"], ["gmail-status"]);
      toast.success("Keys updated");
    },
    onError: (err: Error) => toast.error(err.message),
  });
}
