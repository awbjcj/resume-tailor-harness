import { useLayoutEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";

import { AddUrlDialog } from "./AddUrlDialog";
import { ImportJobsButton } from "./ImportJobsDialog";
import { ManualJobDialog } from "./ManualJobDialog";
import {
  PullDialog,
  DiscoverDialog,
  ReprocessDialog,
  RefreshButton,
} from "./RunLaunchDialogs";

export function RunActions() {
  const { t } = useTranslation();
  const toolbar = useRef<HTMLDivElement>(null);
  const rail = useRef<HTMLDivElement>(null);
  const actions = useRef<HTMLDivElement>(null);
  const [overflow, setOverflow] = useState(false);
  const [atEnd, setAtEnd] = useState(false);

  useLayoutEffect(() => {
    const container = toolbar.current!;
    const viewport = rail.current!;
    const group = actions.current!;
    const measure = () => {
      // Measure against the entire toolbar so the arrow can disappear when
      // a sidebar, language or zoom change makes enough room for every action.
      setOverflow(group.offsetWidth > container.clientWidth);
      setAtEnd(viewport.scrollLeft + viewport.clientWidth >= viewport.scrollWidth - 1);
    };
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    observer.observe(viewport);
    observer.observe(group);
    viewport.addEventListener("scroll", measure);
    measure();
    return () => {
      observer.disconnect();
      viewport.removeEventListener("scroll", measure);
    };
  }, []);

  function scrollActions() {
    const viewport = rail.current!;
    const next = viewport.scrollLeft + viewport.clientWidth * 0.85;
    viewport.scrollTo({ left: atEnd ? 0 : next });
  }

  return (
    <div ref={toolbar} className="col-span-full row-start-2 flex min-w-0 items-center border-t @min-[64rem]/shell:col-span-1 @min-[64rem]/shell:row-start-1 @min-[64rem]/shell:border-0">
      <div
        ref={rail}
        data-fade={overflow ? (atEnd ? "left" : "right") : undefined}
        className="shell-action-rail min-w-0 motion-safe:scroll-smooth"
      >
        <div
          ref={actions}
          role="group"
          aria-label="Job discovery actions"
          className="flex w-max items-center gap-1 px-1 py-2 @min-[76rem]/shell:gap-2"
        >
          <PullDialog />
          <DiscoverDialog />
          <ReprocessDialog />
          <RefreshButton />
          <span aria-hidden="true" className="mx-1 h-5 w-px bg-border" />
          <AddUrlDialog />
          <ManualJobDialog />
          <ImportJobsButton />
        </div>
      </div>
      {overflow && (
        <Button
          variant="ghost"
          size="icon"
          className="ml-1 size-11 text-primary"
          aria-label={t(atEnd ? "shell.firstJobActions" : "shell.moreJobActions")}
          onClick={scrollActions}
        >
          {atEnd ? <ChevronLeft aria-hidden="true" /> : <ChevronRight aria-hidden="true" />}
        </Button>
      )}
    </div>
  );
}
