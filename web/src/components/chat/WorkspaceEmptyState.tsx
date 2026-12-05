import type { ComponentType, ReactNode } from "react";
import { ArrowRight } from "lucide-react";

import { Button } from "@/components/ui/button";

export function WorkspaceEmptyState({
  icon: Icon,
  title,
  description,
  actionLabel,
  onAction,
  busy = false,
  actionIcon,
}: {
  icon: ComponentType<{ className?: string; "aria-hidden"?: "true" }>;
  title: string;
  description: string;
  actionLabel: string;
  onAction: () => void;
  busy?: boolean;
  actionIcon?: ReactNode;
}) {
  return (
    <div className="mx-auto flex w-full max-w-xl flex-1 flex-col items-center justify-center px-4 py-8 text-center wrap-anywhere sm:px-8 sm:py-12">
      <div className="flex size-12 items-center justify-center rounded-xl bg-accent text-accent-foreground">
        <Icon className="size-5" aria-hidden="true" />
      </div>
      <h2 className="mt-4 text-balance text-xl font-semibold tracking-[-0.02em]">{title}</h2>
      <p className="mt-1.5 max-w-[48ch] text-sm leading-6 text-muted-foreground">{description}</p>
      <Button className="mt-5 h-auto min-h-11 max-w-full py-2 whitespace-normal" disabled={busy} onClick={onAction}>
        {actionIcon}
        {actionLabel}
        {!actionIcon ? <ArrowRight aria-hidden="true" /> : null}
      </Button>
    </div>
  );
}
