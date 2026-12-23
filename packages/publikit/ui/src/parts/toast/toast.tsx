import * as React from "react";
import {
  Toast,
  ToastAction,
  ToastClose,
  ToastDescription,
  ToastRegion,
  ToastTitle,
  type ToastData,
  type ToastRegionProps,
  type ToastType,
} from "@ui-sdk/react/toast";
import { CircleCheck, Info, LoaderCircle, OctagonX, TriangleAlert, X } from "lucide-react";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { buttonVariants } from "../button";

/** `data` for a toast that renders its own content instead of title, description and action. */
export interface ToastCustomData {
  content: React.ReactNode;
}

function isCustomData(data: unknown): data is ToastCustomData {
  return typeof data === "object" && data !== null && "content" in data;
}

const stackClassName = cn(
  "absolute inset-x-0 bottom-0 h-(--toast-height) overflow-hidden select-none",
  "z-[calc(100-var(--toast-index))] [--y:calc(var(--toast-index)*-0.75rem)]",
  "[translate:var(--toast-swipe-x,0px)_calc(var(--y)+var(--toast-swipe-y,0px))] [scale:calc(1-var(--toast-index)*0.05)]",
  "transition-[translate,scale,opacity,height] duration-400 ease-[cubic-bezier(0.22,1,0.36,1)]",
  "not-data-[front]:not-data-[expanded]:h-(--toast-front-height)",
  "data-[expanded]:[--y:calc(-1*(var(--toast-offset)+var(--toast-index)*0.75rem))] data-[expanded]:[scale:1]",
  "data-[starting-style]:transition-none data-[starting-style]:data-[front]:[--y:100%]",
  "data-[starting-style]:not-data-[front]:opacity-0 data-[ending-style]:opacity-0",
  "data-[swiping]:transition-none motion-reduce:transition-opacity",
);

const cardClassName =
  "group/toast flex items-start gap-3 rounded-lg border border-border bg-background p-4 text-sm text-foreground shadow-lg";

function ToastTypeIcon({ type }: { type: ToastType }) {
  const iconClassName = "mt-0.5 h-4 w-4 shrink-0";
  switch (type) {
    case "default":
      return null;
    case "success":
      return <CircleCheck aria-hidden className={cn(iconClassName, "text-success")} />;
    case "info":
      return <Info aria-hidden className={cn(iconClassName, "text-primary")} />;
    case "warning":
      return <TriangleAlert aria-hidden className={cn(iconClassName, "text-warning")} />;
    case "error":
      return <OctagonX aria-hidden className={cn(iconClassName, "text-destructive")} />;
    case "loading":
      return (
        <LoaderCircle aria-hidden className={cn(iconClassName, "animate-spin text-muted-foreground motion-reduce:animate-none")} />
      );
    default: {
      const unhandled: never = type;
      return unhandled;
    }
  }
}

function renderToast(data: ToastData<React.ReactNode>, closeLabel: string) {
  const custom = isCustomData(data.data) ? data.data : null;
  return (
    <Toast
      className={cn(stackClassName, !custom && cardClassName)}
      render={(props, state) => (
        <li {...props} inert={state.leaving || (!state.expanded && state.index > 0) || undefined} />
      )}
    >
      {custom ? (
        custom.content
      ) : (
        <>
          <ToastTypeIcon type={data.type} />
          <div className="min-w-0 flex-1 space-y-1">
            <ToastTitle className="font-medium leading-snug" />
            {data.description ? <ToastDescription className="text-muted-foreground" /> : null}
          </div>
          {data.action ? (
            <ToastAction className={cn(buttonVariants({ size: "sm" }), "h-7 shrink-0 px-2 text-xs")} />
          ) : null}
          {data.dismissible !== false ? (
            <ToastClose
              aria-label={closeLabel}
              className="-me-1 -mt-1 shrink-0 rounded-sm p-1 text-muted-foreground opacity-0 transition-opacity hover:text-foreground focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring group-hover/toast:opacity-100 [@media(hover:none)]:opacity-100"
            >
              <X aria-hidden className="h-3.5 w-3.5" />
            </ToastClose>
          ) : null}
        </>
      )}
    </Toast>
  );
}

/**
 * No `side` / `align`: the region is fixed at the bottom end because the stack is built to grow
 * upward from there (offsets, swipe and enter animation all assume it).
 */
export type ToasterProps = Omit<ToastRegionProps, "children" | "toaster" | "side" | "align">;

/**
 * The app's one toast region, at the bottom end. Mount it once near the root; call `toast`
 * from anywhere. The close button shows on hover or focus, and always on touch screens.
 */
function Toaster({ className, ...props }: ToasterProps) {
  const labels = useUiLabels();
  return (
    <ToastRegion
      aria-label={labels.notifications}
      side="bottom"
      align="end"
      className={cn(
        "m-0 overflow-visible border-0 bg-transparent p-0",
        "inset-auto end-4 bottom-4 w-[min(calc(100vw-2rem),22.25rem)] h-(--toast-front-height)",
        "data-[expanded]:h-[calc(var(--toast-stack-height)+(var(--toast-count)-1)*0.75rem)]",
        "transition-[height] duration-400",
        className,
      )}
      {...props}
    >
      {(data) => renderToast(data, labels.close)}
    </ToastRegion>
  );
}

export { Toaster };
