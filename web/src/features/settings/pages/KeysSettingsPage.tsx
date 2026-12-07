import { Navigate, useLocation } from "react-router-dom";

import { Field, FieldGroup, FieldLabel, FieldSet } from "@/components/ui/field";
import {
  findCatalogModel,
  ModelPicker,
  ModelTuningControls,
} from "../ModelPicker";
import { SecretsForm } from "../forms/SecretsForm";
import { SaveBar } from "../SaveBar";
import { useConfig, useSaveConfig } from "../use-config";
import { useDraft } from "../use-draft";
import { useModelCatalog } from "../use-model-catalog";
import { useSaveSecrets, useSecrets } from "../use-secrets";
import { SettingsPage, SettingsSection } from "../SettingsPage";

const AI_KEYS = new Set(["anthropicApiKey", "openaiApiKey", "geminiApiKey", "deepseekApiKey"]);

type ModelsDoc = {
  cheapModel: string;
  midModel: string;
  premiumModel: string;
  cheapReasoningEffort: string | null;
  midReasoningEffort: string | null;
  premiumReasoningEffort: string | null;
};

type ModelField = {
  tier: "cheap" | "mid" | "premium";
  key: "cheapModel" | "midModel" | "premiumModel";
  effortKey: "cheapReasoningEffort" | "midReasoningEffort" | "premiumReasoningEffort";
  label: string;
};

const MODEL_FIELDS: ModelField[] = [
  { tier: "cheap", key: "cheapModel", effortKey: "cheapReasoningEffort", label: "Cheap tier model" },
  { tier: "mid", key: "midModel", effortKey: "midReasoningEffort", label: "Mid tier model" },
  { tier: "premium", key: "premiumModel", effortKey: "premiumReasoningEffort", label: "Premium tier model" },
];

export function KeysSettingsPage() {
  const secrets = useSecrets();
  const saveSecrets = useSaveSecrets();
  const models = useConfig("/api/config/models");
  const saveModels = useSaveConfig("/api/config/models");
  const catalog = useModelCatalog();
  const { draft, setDraft, dirty, reset } = useDraft(models.data as ModelsDoc | undefined);
  const location = useLocation();

  // Preserve OAuth links created before Gmail moved to email settings.
  if (new URLSearchParams(location.search).has("gmail")) {
    return <Navigate to={`/settings/notifications${location.search}${location.hash}`} replace />;
  }

  const error = secrets.error ?? models.error;
  if (!secrets.data || !draft) return <SettingsPage title="API keys & models" loading={!error} error={error}
    onRetry={() => Promise.all([secrets.refetch(), models.refetch()])} />;
  const serviceKeys = secrets.data.filter((secret) => !AI_KEYS.has(secret.key) &&
    !["googleOauthClientId", "googleOauthClientSecret", "workspaceAgentOauthClientId", "workspaceAgentOauthClientSecret"].includes(secret.key));

  return (
    <SettingsPage title="API keys & models" error={error} onRetry={() => Promise.all([secrets.refetch(), models.refetch()])} description="Connect an AI provider, then pick a model for each price tier.">
      <SettingsSection title="AI provider keys" description="Save each key on its own. After saving, you'll only see its last four characters.">
        <SecretsForm statuses={secrets.data.filter((secret) => AI_KEYS.has(secret.key))} saving={saveSecrets.isPending}
          onSave={(patch) => saveSecrets.mutateAsync(patch)} />
      </SettingsSection>
      <SettingsSection title="Model tiers" description="Pick a model for each tier, then save all your model choices below.">
        <FieldSet disabled={saveModels.isPending}>
        <FieldGroup className="gap-6">
          {MODEL_FIELDS.map((f) => {
            const model = findCatalogModel(catalog.data, draft[f.key]);
            return (
              <Field key={f.key}>
                <FieldLabel htmlFor={f.key}>{f.label}</FieldLabel>
                <ModelPicker
                  id={f.key}
                  value={draft[f.key]}
                  catalog={catalog.data}
                  tier={f.tier}
                  onChange={(value) => {
                    const next = findCatalogModel(catalog.data, value);
                    setDraft({
                      ...draft,
                      [f.key]: value,
                      [f.effortKey]: next?.reasoningEfforts.includes(
                        draft[f.effortKey] ?? "",
                      )
                        ? draft[f.effortKey]
                        : null,
                    });
                  }}
                />
                {model && (
                  <ModelTuningControls
                    modelId={draft[f.key]}
                    reasoningEffort={draft[f.effortKey]}
                    catalog={catalog.data}
                    onReasoningEffortChange={(value) =>
                      setDraft({ ...draft, [f.effortKey]: value })
                    }
                  />
                )}
              </Field>
            );
          })}
        </FieldGroup>
        </FieldSet>
      </SettingsSection>
      {serviceKeys.length > 0 && <SettingsSection title="Discovery & service access" description="Use these keys to connect job sites and other services. Save each key on its own.">
        <SecretsForm statuses={serviceKeys} saving={saveSecrets.isPending} onSave={(patch) => saveSecrets.mutateAsync(patch)} />
      </SettingsSection>}
      <SaveBar dirty={dirty} saving={saveModels.isPending} canSave={MODEL_FIELDS.every((field) => draft[field.key].trim().length > 0)}
        onSave={() => saveModels.mutate(draft as never, { onSuccess: (saved) => setDraft(saved as ModelsDoc) })}
        onDiscard={reset} />
    </SettingsPage>
  );
}
