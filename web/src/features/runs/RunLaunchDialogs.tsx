import { useState } from "react";
import { ArrowDownToLine, Compass, RefreshCw } from "lucide-react";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { DeferredDialogBody } from "@/components/DeferredDialogBody";
import { launchers, useLaunchRun } from "./use-launch-run";

const loadPull = () => import("./PullForm");
const loadReprocess = () => import("./ReprocessForm");

export function PullDialog({ triggerLabel = "Pull" }: { triggerLabel?: string } = {}) {
  const [open, setOpen] = useState(false);
  return <Dialog open={open} onOpenChange={setOpen}>
    <DialogTrigger render={<Button size="sm"><ArrowDownToLine aria-hidden="true" />{triggerLabel}</Button>} />
    <DeferredDialogBody active={open} title="Pull from connectors" load={loadPull} bodyProps={{ onStarted: () => setOpen(false) }} />
  </Dialog>;
}

export function DiscoverDialog() {
  const { launch } = useLaunchRun();
  return (
    <Button
      size="sm"
      variant="ghost"
      onClick={() => launch("discover", () => launchers.discover())}
    >
      <Compass aria-hidden="true" />
      Discover
    </Button>
  );
}

export function RefreshButton() {
  const { launch } = useLaunchRun();
  return (
    <Tooltip>
      <TooltipTrigger render={
        <Button size="icon-sm" variant="ghost" aria-label="Refresh" onClick={() => launch("refresh", () => launchers.refresh())}>
          <RefreshCw aria-hidden="true" />
        </Button>
      } />
      <TooltipContent>Refresh</TooltipContent>
    </Tooltip>
  );
}


export function ReprocessDialog() {
  const [open, setOpen] = useState(false);
  return <Dialog open={open} onOpenChange={setOpen}>
    <DialogTrigger render={<Button size="sm" variant="ghost">Reprocess</Button>} />
    <DeferredDialogBody active={open} title="Reprocess" load={loadReprocess} bodyProps={{ onStarted: () => setOpen(false) }} />
  </Dialog>;
}
