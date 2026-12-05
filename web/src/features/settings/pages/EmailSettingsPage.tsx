import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";

import { GmailCard } from "../GmailCard";
import { MailboxConnections } from "../MailboxConnections";
import { SecretsForm } from "../forms/SecretsForm";
import { useGmailConnectOutcome } from "../use-gmail";
import { useSaveSecrets, useSecrets } from "../use-secrets";
import { EmailNotificationsPage } from "./EmailNotificationsPage";
import { SettingsPage } from "../SettingsPage";

export function EmailSettingsPage() {
  const secrets = useSecrets();
  const saveSecrets = useSaveSecrets();
  useGmailConnectOutcome();

  return (
    <SettingsPage title="Email & notifications" description="Connect an inbox to track applications. Choose the address for your update emails.">
      <div className="flex min-w-0 flex-col gap-4">
        <GmailCard />
        <MailboxConnections />
        <details className="rounded-lg border px-4">
          <summary className="min-h-11 cursor-pointer rounded-md py-3 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring">
            Custom Gmail OAuth client (optional)
          </summary>
          <div className="flex flex-col gap-4 pb-4 pt-1">
            <p className="text-sm text-muted-foreground">
              Leave these fields blank to use the app's Gmail connection. Fill them in if you need to use your own Google OAuth client.
            </p>
            {secrets.isError ? (
              <Alert variant="destructive">
                <AlertDescription>
                  <p>Could not load Gmail client settings.</p>
                  <Button variant="outline" onClick={() => void secrets.refetch()}>Retry</Button>
                </AlertDescription>
              </Alert>
            ) : secrets.data ? (
              <SecretsForm
                statuses={secrets.data.filter((secret) =>
                  secret.key === "workspaceAgentOauthClientId" || secret.key === "workspaceAgentOauthClientSecret",
                )}
                saving={saveSecrets.isPending}
                onSave={(patch) => saveSecrets.mutateAsync(patch)}
              />
            ) : (
              <Skeleton className="h-24 w-full" aria-label="Loading Gmail client settings" />
            )}
          </div>
        </details>
      </div>
      <Separator />
      <section aria-label="Email notifications">
        <EmailNotificationsPage embedded />
      </section>
    </SettingsPage>
  );
}
