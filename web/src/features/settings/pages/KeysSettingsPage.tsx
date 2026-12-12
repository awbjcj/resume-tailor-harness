import { Navigate, useLocation } from "react-router-dom";

import { QueryFeedback } from "@/components/QueryFeedback";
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

const MODEL_FIELDS = [
  { tier: "cheap", key: "cheapModel", effortKey: "cheapReasoningEffort", label: "Cheap tier model" },
  { tier: "mid", key: "midModel", effortKey: "midReasoningEffort", label: "Mid tier model" },
  { tier: "premium", key: "premiumModel", effortKey: "premiumReasoningEffort", label: "Premium tier model" },
] as const;

export function KeysSettingsPage() {
  const secrets = useSecrets();
  const saveSecrets = useSaveSecrets();
  const models = useConfig("/api/config/models");
  const saveModels = useSaveConfig("/api/config/models");
  const catalog = useModelCatalog();
  const { draft, setDraft, dirty, reset } = useDraft(models.data);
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
        {catalog.error && <QueryFeedback error={catalog.error} onRetry={catalog.refetch} />}
        <FieldSet disabled={saveModels.isPending}>
          <FieldGroup className="gap-6">
            {MODEL_FIELDS.map(({ tier, key, effortKey, label }) => (
              <Field key={key}>
                <FieldLabel htmlFor={key}>{label}</FieldLabel>
                <ModelPicker
                  id={key}
                  value={draft[key]}
                  catalog={catalog.data}
                  tier={tier}
                  onChange={(value) => {
                    const next = findCatalogModel(catalog.data, value);
                    const effort = draft[effortKey];
                    setDraft({
                      ...draft,
                      [key]: value,
                      [effortKey]: effort && next?.reasoningEfforts.includes(effort) ? effort : null,
                    });
                  }}
                />
                <ModelTuningControls
                  modelId={draft[key]}
                  reasoningEffort={draft[effortKey] ?? null}
                  catalog={catalog.data}
                  onReasoningEffortChange={(value) => setDraft({ ...draft, [effortKey]: value })}
                />
              </Field>
            ))}
          </FieldGroup>
        </FieldSet>
      </SettingsSection>
      {serviceKeys.length > 0 && <SettingsSection title="Discovery & service access" description="Use these keys to connect job sites and other services. Save each key on its own.">
        <SecretsForm statuses={serviceKeys} saving={saveSecrets.isPending} onSave={(patch) => saveSecrets.mutateAsync(patch)} />
      </SettingsSection>}
      <SaveBar dirty={dirty} saving={saveModels.isPending} canSave={MODEL_FIELDS.every((field) => draft[field.key].trim().length > 0)}
        onSave={() => saveModels.mutate(draft, { onSuccess: setDraft })}
        onDiscard={reset} />
    </SettingsPage>
  );
}
