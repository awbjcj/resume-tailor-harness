import { useId, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Archive, Download } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { QueryFeedback } from "@/components/QueryFeedback";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { apiUrl, authHeaders, openDownload } from "@/lib/api/client";

import { ResetSectionButton } from "../ResetSectionButton";
import { SettingsPage } from "../SettingsPage";
import {
  type SettingsSection,
  useSettingsSections,
} from "../use-settings-sections";

type Preview = {
  sections: SettingsSection[];
  unknownSections: string[];
};

async function post(path: string, file: File): Promise<unknown> {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(apiUrl(path), {
    method: "POST",
    headers: authHeaders(),
    body: form,
  });
  const body = await response.json();
  if (!response.ok) {
    throw new Error(body?.error?.message ?? "Request failed");
  }
  return body;
}

/** Canonical, complete surface for the settings registry: profile_sources
 *  and the three correction ledgers have no dedicated Settings page, so this
 *  table -- not the per-page shortcut buttons in Task 10 -- is what makes
 *  every customizable section transferable and resettable. */
export function BackupSettingsPage() {
  const fileId = useId();
  const queryClient = useQueryClient();
  const { data: sections = [], isLoading, error, refetch } = useSettingsSections();
  const fileInput = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<(Preview & { file: File }) | null>(null);
  const [pending, setPending] = useState<"preview" | "apply" | null>(null);
  const previewRequest = useRef(0);

  async function choose(chosen: File | null) {
    const request = ++previewRequest.current;
    setPreview(null);
    setPending(chosen ? "preview" : null);
    if (!chosen) return;
    try {
      const next = (await post("/api/settings/bundle/preview", chosen)) as Preview;
      if (request === previewRequest.current) setPreview({ ...next, file: chosen });
    } catch (error) {
      if (request === previewRequest.current) {
        if (fileInput.current) fileInput.current.value = "";
        toast.error((error as Error).message);
      }
    } finally {
      if (request === previewRequest.current) setPending(null);
    }
  }

  async function apply() {
    if (!preview || pending) return;
    setPending("apply");
    try {
      await post("/api/settings/bundle?confirm=APPLY", preview.file);
      toast.success("Settings bundle applied");
      if (fileInput.current) fileInput.current.value = "";
      setPreview(null);
      await queryClient.invalidateQueries();
    } catch (error) {
      toast.error((error as Error).message);
    } finally {
      setPending(null);
    }
  }

  return (
    <SettingsPage title="Backup" description="Save a copy of your settings, see what an import will change, or reset one section.">
      <Card>
        <CardHeader className="border-b">
          <CardTitle>
            <h2>Settings bundle</h2>
          </CardTitle>
          <CardDescription>
            Use this file to move the settings below to another installation. Jobs, your profile, and API keys stay out of the file.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="outline"
              onClick={() => void openDownload("/api/settings/bundle")}
            >
              <Download data-icon="inline-start" />
              Export settings
            </Button>
          </div>
          <Field>
            <FieldLabel htmlFor={fileId}>Bundle file</FieldLabel>
            <Input
              ref={fileInput}
              id={fileId}
              type="file"
              disabled={pending === "apply"}
              accept=".tar.gz,.tgz,application/gzip"
              onChange={(event) => void choose(event.target.files?.[0] ?? null)}
            />
          </Field>
          {pending === "preview" && <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner />Reading settings bundle…</p>}
          {preview ? (
            <div className="rounded-lg border p-4 text-sm">
              <p>
                <strong>This bundle will replace:</strong>{" "}
                {preview.sections.map((section) => section.label).join(", ") ||
                  "nothing"}
                . Your other settings are untouched.
              </p>
              {preview.unknownSections.length > 0 ? (
                <p className="mt-2 text-muted-foreground">
                  Ignoring {preview.unknownSections.length} section(s) this
                  version does not recognize.
                </p>
              ) : null}
              <Button
                className="mt-3"
                disabled={pending === "apply" || preview.sections.length === 0}
                onClick={() => void apply()}
              >
                {pending === "apply" ? <Spinner data-icon="inline-start" /> : null}
                Apply bundle
              </Button>
            </div>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="border-b">
          <div className="flex items-start gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted text-foreground">
              <Archive aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-1">
              <CardTitle>
                <h2>Customizable settings</h2>
              </CardTitle>
            </div>
          </div>
        </CardHeader>
        <CardContent className="flex flex-col divide-y">
          {isLoading || error ? <QueryFeedback error={error} onRetry={refetch} /> : null}
          {sections.map((section) => (
            <div
              key={section.id}
              className="flex flex-wrap items-center gap-3 py-3"
            >
              <span className="font-medium">{section.label}</span>
              <Badge variant={section.customized ? "default" : "outline"}>
                {section.customized ? "Customized" : "Default"}
              </Badge>
              <div className="ml-auto">
                <ResetSectionButton
                  sectionId={section.id}
                  label={section.label}
                  note={
                    section.id === "skill_overrides"
                      ? "Takes effect on your next profile build."
                      : undefined
                  }
                />
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </SettingsPage>
  );
}
