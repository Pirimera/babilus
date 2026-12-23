import type { ComponentProps } from "react";
import {
  Resizable as ResizablePrimitive,
  ResizableHandle as ResizableHandlePrimitive,
  ResizablePanel as ResizablePanelPrimitive,
} from "@ui-sdk/react/resizable";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";

type ClassName = string | undefined;

type ResizablePanelGroupProps = ComponentProps<typeof ResizablePrimitive> & { className?: ClassName };

function ResizablePanelGroup({ className, ...props }: ResizablePanelGroupProps) {
  return <ResizablePrimitive className={cn("h-full w-full min-w-0", className)} {...props} />;
}

type ResizablePanelProps = ComponentProps<typeof ResizablePanelPrimitive> & { className?: ClassName };

/** Panels clip; children that need to scroll do it through `ScrollArea`. */
function ResizablePanel({ className, ...props }: ResizablePanelProps) {
  return <ResizablePanelPrimitive className={cn("overflow-hidden", className)} {...props} />;
}

type ResizableHandleProps = ComponentProps<typeof ResizableHandlePrimitive> & {
  className?: ClassName;
  withHandle?: boolean;
};

function ResizableHandle({ "aria-label": ariaLabel, withHandle, className, ...props }: ResizableHandleProps) {
  const { resizePanels } = useUiLabels();
  return (
    <ResizableHandlePrimitive
      aria-label={ariaLabel ?? resizePanels}
      className={cn(
        "relative flex w-px items-center justify-center bg-border ring-offset-background after:absolute after:inset-y-0 after:start-1/2 after:w-1 after:-translate-x-1/2 rtl:after:translate-x-1/2 focus-visible:ring-1 focus-visible:ring-ring focus-visible:outline-hidden data-[dragging]:bg-ring data-[hovering]:bg-ring/60",
        "data-[orientation=vertical]:h-px data-[orientation=vertical]:w-full data-[orientation=vertical]:after:inset-x-0 data-[orientation=vertical]:after:inset-y-auto data-[orientation=vertical]:after:top-1/2 data-[orientation=vertical]:after:h-1 data-[orientation=vertical]:after:w-full data-[orientation=vertical]:after:translate-x-0 data-[orientation=vertical]:after:-translate-y-1/2 data-[orientation=vertical]:[&>div]:rotate-90",
        className,
      )}
      {...props}
    >
      {withHandle && (
        <div className="z-10 flex h-6 w-1.5 shrink-0 rounded-lg border border-border bg-background" aria-hidden="true" />
      )}
    </ResizableHandlePrimitive>
  );
}

export { ResizablePanelGroup, ResizablePanel, ResizableHandle };
export type { ResizablePanelGroupProps, ResizablePanelProps, ResizableHandleProps };
