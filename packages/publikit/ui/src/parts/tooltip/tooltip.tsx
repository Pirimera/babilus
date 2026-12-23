import * as React from "react";
import {
  Tooltip as TooltipPrimitive,
  TooltipArrow as TooltipArrowPrimitive,
  TooltipContent as TooltipContentPrimitive,
  TooltipShortcut as TooltipShortcutPrimitive,
  TooltipTrigger as TooltipTriggerPrimitive,
} from "@ui-sdk/react/tooltip";

import { cn } from "@publikit/utils";
import { popupArrowClassName } from "../../internal/popup-arrow-class-name";

export type TooltipProps = React.ComponentProps<typeof TooltipPrimitive>;
export type TooltipTriggerProps = React.ComponentProps<typeof TooltipTriggerPrimitive>;
export type TooltipContentProps = React.ComponentProps<typeof TooltipContentPrimitive>;
export type TooltipShortcutProps = React.ComponentProps<typeof TooltipShortcutPrimitive>;
export type TooltipArrowProps = React.ComponentProps<typeof TooltipArrowPrimitive>;

const Tooltip = TooltipPrimitive;

/**
 * A disabled control still needs to take focus and hover to show its tooltip: give a
 * disabled `Button` trigger `focusableWhenDisabled`, which keeps it focusable.
 */
function TooltipTrigger(props: TooltipTriggerProps) {
  return <TooltipTriggerPrimitive {...props} />;
}

function TooltipContent({ className, sideOffset = 4, ...props }: TooltipContentProps) {
  return (
    <TooltipContentPrimitive
      sideOffset={sideOffset}
      className={cn(
        "m-0 origin-[var(--transform-origin)] rounded-md border bg-popover px-3 py-1.5 text-sm text-popover-foreground shadow-md transition-[opacity,scale] duration-150 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 data-[ending-style]:scale-95 data-[ending-style]:opacity-0 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}

function TooltipArrow({ className, ...props }: TooltipArrowProps) {
  return <TooltipArrowPrimitive className={cn(popupArrowClassName, className)} {...props} />;
}

function TooltipShortcut({ className, ...props }: TooltipShortcutProps) {
  return (
    <TooltipShortcutPrimitive
      className={cn("ms-2 text-xs tracking-widest text-muted-foreground", className)}
      {...props}
    />
  );
}

export { Tooltip, TooltipArrow, TooltipContent, TooltipShortcut, TooltipTrigger };
