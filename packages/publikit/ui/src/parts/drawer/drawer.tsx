"use client";

import * as React from "react";
import {
  Drawer as DrawerPrimitive,
  DrawerBackdrop,
  DrawerClose as DrawerClosePrimitive,
  DrawerContent as DrawerContentPrimitive,
  DrawerDescription as DrawerDescriptionPrimitive,
  DrawerTitle as DrawerTitlePrimitive,
  DrawerTrigger as DrawerTriggerPrimitive,
} from "@ui-sdk/react/drawer";
import { X } from "lucide-react";

import { cn } from "@publikit/utils";
import { useIsMobile } from "@publikit/hooks";
import { useUiLabels } from "../../labels/ui-labels-context";
import type { WithNodeChildren } from "../../internal/node-children";
import { dialogBackdropClassName, dialogCloseButtonClassName } from "../../internal/dialog-class-names";

/** `start` / `end` are logical: the inline start and end edge, swapped in right-to-left layouts. */
export type DrawerSide = "top" | "end" | "bottom" | "start";

type DrawerContextProps = {
  modal: boolean | "trap-focus";
  showSwipeHandle: boolean;
  side: DrawerSide;
};

const DrawerContext = React.createContext<DrawerContextProps | null>(null);

function useDrawer() {
  const context = React.useContext(DrawerContext);

  if (!context) {
    throw new Error("useDrawer must be used within a Drawer.");
  }

  return context;
}

/**
 * A drawer is a panel beside the page, so it is non-modal by default (`modal={false}`) and
 * an outside press closes it. Pass `modal` for a blocking sheet with a backdrop.
 */
export type DrawerProps = Omit<React.ComponentProps<typeof DrawerPrimitive>, "side"> & {
  /** The grip shown on bottom sheets. It is a pointer affordance only: Escape and the close button cover the keyboard. */
  showSwipeHandle?: boolean;
  /** When omitted, opens from the bottom on mobile and from the inline end on desktop. */
  side?: DrawerSide;
};

function Drawer({ modal = false, closeOnOutsidePress = true, showSwipeHandle, side: sideProp, ...props }: DrawerProps) {
  const isMobile = useIsMobile();
  const side = sideProp ?? (isMobile ? "bottom" : "end");
  const resolvedShowSwipeHandle = showSwipeHandle ?? side === "bottom";
  const contextValue = React.useMemo(
    () => ({ modal, showSwipeHandle: resolvedShowSwipeHandle, side }),
    [modal, resolvedShowSwipeHandle, side],
  );

  return (
    <DrawerContext.Provider value={contextValue}>
      <DrawerPrimitive modal={modal} closeOnOutsidePress={closeOnOutsidePress} side={side} {...props} />
    </DrawerContext.Provider>
  );
}

export type DrawerTriggerProps = React.ComponentProps<typeof DrawerTriggerPrimitive>;
export type DrawerCloseProps = React.ComponentProps<typeof DrawerClosePrimitive>;
export type DrawerOverlayProps = React.ComponentProps<typeof DrawerBackdrop>;
export type DrawerSwipeHandleProps = React.ComponentProps<"div">;
export type DrawerHeaderProps = React.ComponentProps<"div">;
export type DrawerFooterProps = React.ComponentProps<"div">;
export type DrawerTitleProps = React.ComponentProps<typeof DrawerTitlePrimitive>;
export type DrawerDescriptionProps = React.ComponentProps<typeof DrawerDescriptionPrimitive>;

function DrawerTrigger(props: DrawerTriggerProps) {
  return <DrawerTriggerPrimitive {...props} />;
}

function DrawerClose(props: DrawerCloseProps) {
  return <DrawerClosePrimitive {...props} />;
}

function DrawerOverlay({ className, ...props }: DrawerOverlayProps) {
  return <DrawerBackdrop data-slot="drawer-overlay" className={cn(dialogBackdropClassName, className)} {...props} />;
}

function DrawerSwipeHandle({ className, ...props }: DrawerSwipeHandleProps) {
  return (
    <div
      data-slot="drawer-grip"
      aria-hidden="true"
      className={cn(
        "relative z-10 flex h-3 w-full shrink-0 cursor-grab justify-center transition-opacity duration-200 after:block after:h-1 after:w-24 after:shrink-0 after:rounded-full after:bg-muted active:cursor-grabbing",
        "group-data-[side=bottom]/drawer:items-end group-data-[side=top]/drawer:order-last group-data-[side=top]/drawer:items-start",
        className,
      )}
      {...props}
    />
  );
}

const sideClassName: Record<DrawerSide, string> = {
  end:
    "mt-(--drawer-inset-top) me-(--drawer-inset-end) mb-(--drawer-inset-bottom) w-(--drawer-content-width) max-w-(--drawer-content-max-width) flex-row shadow-[-20px_0_48px_-16px_rgb(0_0_0/0.55),0_0_28px_-10px_rgb(0_0_0/0.4),0_0_0_1px_color-mix(in_oklab,var(--color-foreground)_8%,transparent)] rtl:shadow-[20px_0_48px_-16px_rgb(0_0_0/0.55),0_0_28px_-10px_rgb(0_0_0/0.4),0_0_0_1px_color-mix(in_oklab,var(--color-foreground)_8%,transparent)] after:inset-y-0 after:start-[calc(100%+var(--drawer-inset-end))] after:w-(--bleed)",
  start:
    "mt-(--drawer-inset-top) mb-(--drawer-inset-bottom) ms-(--drawer-inset-start) w-(--drawer-content-width) max-w-(--drawer-content-max-width) flex-row shadow-[20px_0_48px_-16px_rgb(0_0_0/0.55),0_0_28px_-10px_rgb(0_0_0/0.4),0_0_0_1px_color-mix(in_oklab,var(--color-foreground)_8%,transparent)] rtl:shadow-[-20px_0_48px_-16px_rgb(0_0_0/0.55),0_0_28px_-10px_rgb(0_0_0/0.4),0_0_0_1px_color-mix(in_oklab,var(--color-foreground)_8%,transparent)] after:inset-y-0 after:end-[calc(100%+var(--drawer-inset-start))] after:w-(--bleed)",
  bottom:
    "mx-(--drawer-inset-start) mb-(--drawer-inset-bottom) w-auto max-w-none max-h-(--drawer-content-max-height) shadow-[0_-20px_48px_-16px_rgb(0_0_0/0.65),0_-1px_0_0_color-mix(in_oklab,var(--color-foreground)_8%,transparent)] after:inset-x-0 after:top-[calc(100%+var(--drawer-inset-bottom))] after:h-(--bleed)",
  top:
    "mx-(--drawer-inset-start) mt-(--drawer-inset-top) w-auto max-w-none max-h-(--drawer-content-max-height) shadow-[0_20px_48px_-16px_rgb(0_0_0/0.65),0_1px_0_0_color-mix(in_oklab,var(--color-foreground)_8%,transparent)] after:inset-x-0 after:bottom-[calc(100%+var(--drawer-inset-top))] after:h-(--bleed)",
};

export type DrawerContentProps = WithNodeChildren<React.ComponentProps<typeof DrawerContentPrimitive>> & {
  /** Show the top-end close control. It stays in view while the body scrolls. Default: `true`. */
  showCloseButton?: boolean;
  /** Accessible name of the close control. Default: `UiLabels.close`. */
  closeButtonLabel?: string;
  /** Classes applied to the inner scroll/content slot (not the sheet shell). */
  contentClassName?: string;
};

function DrawerContent({
  className,
  contentClassName,
  children,
  showCloseButton = true,
  closeButtonLabel,
  ...props
}: DrawerContentProps) {
  const { modal, showSwipeHandle, side } = useDrawer();
  const labels = useUiLabels();
  const horizontal = side === "start" || side === "end";

  return (
    <>
      {modal === true && <DrawerOverlay />}
      <DrawerContentPrimitive
        className={cn(
          // Side drawers nest inside the main card, so their insets add a gap that keeps the
          // drawer edges off AppShellMain's borders.
          "[--drawer-nest-gap:0px] [--drawer-inset-top:var(--layout-shell-inset,0.625rem)] [--drawer-inset-end:var(--layout-shell-inset,0.625rem)] [--drawer-inset-bottom:var(--layout-shell-inset,0.625rem)] [--drawer-inset-start:var(--layout-shell-inset,0.625rem)] [--bleed:3rem]",
          horizontal &&
            "[--drawer-nest-gap:0.375rem] [--drawer-inset-top:calc(var(--layout-shell-inset,0.625rem)+var(--drawer-nest-gap))] [--drawer-inset-bottom:calc(var(--layout-shell-inset,0.625rem)+var(--drawer-nest-gap))] md:[--drawer-inset-top:calc(var(--layout-titlebar-height,0px)+var(--layout-header-height,3rem)+var(--drawer-nest-gap))]",
          side === "end" && "[--drawer-inset-end:calc(var(--layout-shell-inset,0.625rem)+var(--drawer-nest-gap))]",
          side === "start" && "[--drawer-inset-start:calc(var(--layout-shell-inset,0.625rem)+var(--drawer-nest-gap))]",
          "[--drawer-content-width:min(20rem,calc(100%-var(--drawer-inset-start)-var(--drawer-inset-end)))] sm:[--drawer-content-width:min(22rem,calc(100%-var(--drawer-inset-start)-var(--drawer-inset-end)))] [--drawer-content-max-width:22rem] [--drawer-content-max-height:calc(100dvh-var(--layout-titlebar-height,0px)-var(--drawer-inset-top)-var(--drawer-inset-bottom))]",
          "group/drawer flex h-auto min-h-0 flex-col gap-0 rounded-xl border border-border bg-background p-0 text-sm text-foreground outline-none select-none [interpolate-size:allow-keywords]",
          "transition-[width,max-width,height,opacity,filter,box-shadow,scale] duration-450 ease-[cubic-bezier(0.22,1,0.36,1)] data-[dragging]:transition-none motion-reduce:transition-none",
          "[scale:calc(1-var(--drawer-stack,0)*0.05)] brightness-[calc(1-var(--drawer-stack,0)*0.05)]",
          // Swipe fill covers the area past the screen edge. It starts after the inset:
          // a fill at the sheet edge would paint a solid block in the visible nest gap.
          "after:pointer-events-none after:absolute after:bg-(--drawer-bleed-background,var(--color-background))",
          sideClassName[side],
          className,
        )}
        {...props}
      >
        {showSwipeHandle && <DrawerSwipeHandle />}
        <div
          data-slot="drawer-body"
          className={cn(
            "relative flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain rounded-[inherit] select-text group-data-[dragging]/drawer:select-none",
            contentClassName,
          )}
        >
          {children}
        </div>
        {showCloseButton ? (
          <DrawerClosePrimitive data-slot="drawer-close" className={cn(dialogCloseButtonClassName, "z-10")}>
            <X className="h-4 w-4" aria-hidden />
            <span className="sr-only">{closeButtonLabel ?? labels.close}</span>
          </DrawerClosePrimitive>
        ) : null}
      </DrawerContentPrimitive>
    </>
  );
}

function DrawerHeader({ className, ...props }: DrawerHeaderProps) {
  return (
    <div
      data-slot="drawer-header"
      className={cn(
        "flex shrink-0 flex-col gap-0.5 p-4 pb-0 text-start max-md:group-data-[side=bottom]/drawer:text-center max-md:group-data-[side=top]/drawer:text-center",
        className,
      )}
      {...props}
    />
  );
}

function DrawerFooter({ className, ...props }: DrawerFooterProps) {
  return (
    <div data-slot="drawer-footer" className={cn("mt-auto flex shrink-0 flex-col gap-2 p-4 pt-0", className)} {...props} />
  );
}

function DrawerTitle({ className, ...props }: DrawerTitleProps) {
  return <DrawerTitlePrimitive className={cn("m-0 text-base font-medium text-foreground", className)} {...props} />;
}

function DrawerDescription({ className, ...props }: DrawerDescriptionProps) {
  return (
    <DrawerDescriptionPrimitive className={cn("text-sm text-balance text-muted-foreground", className)} {...props} />
  );
}

export {
  Drawer,
  DrawerOverlay,
  DrawerSwipeHandle,
  DrawerTrigger,
  DrawerClose,
  DrawerContent,
  DrawerHeader,
  DrawerFooter,
  DrawerTitle,
  DrawerDescription,
};
