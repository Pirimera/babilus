import * as React from "react";
import {
  Popover as PopoverPrimitive,
  PopoverArrow as PopoverArrowPrimitive,
  PopoverClose as PopoverClosePrimitive,
  PopoverContent as PopoverContentPrimitive,
  PopoverDescription as PopoverDescriptionPrimitive,
  PopoverTitle as PopoverTitlePrimitive,
  PopoverTrigger as PopoverTriggerPrimitive,
} from "@ui-sdk/react/popover";

import { cn } from "@publikit/utils";
import { popupArrowClassName } from "../../internal/popup-arrow-class-name";

export type PopoverProps = React.ComponentProps<typeof PopoverPrimitive>;
export type PopoverTriggerProps = React.ComponentProps<typeof PopoverTriggerPrimitive>;
export type PopoverContentProps = React.ComponentProps<typeof PopoverContentPrimitive>;
export type PopoverCloseProps = React.ComponentProps<typeof PopoverClosePrimitive>;
export type PopoverTitleProps = React.ComponentProps<typeof PopoverTitlePrimitive>;
export type PopoverDescriptionProps = React.ComponentProps<typeof PopoverDescriptionPrimitive>;
export type PopoverArrowProps = React.ComponentProps<typeof PopoverArrowPrimitive>;

const Popover = PopoverPrimitive;

function PopoverTrigger(props: PopoverTriggerProps) {
  return <PopoverTriggerPrimitive {...props} />;
}

function PopoverClose(props: PopoverCloseProps) {
  return <PopoverClosePrimitive {...props} />;
}

function PopoverContent({ className, align = "center", sideOffset = 4, ...props }: PopoverContentProps) {
  return (
    <PopoverContentPrimitive
      align={align}
      sideOffset={sideOffset}
      className={cn(
        "m-0 w-72 origin-[var(--transform-origin)] rounded-md border bg-popover p-4 text-popover-foreground shadow-md outline-none transition-[opacity,scale] duration-150 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 data-[ending-style]:scale-95 data-[ending-style]:opacity-0 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}

/** Names the popover (its `role="dialog"` is labelled by it). */
function PopoverTitle({ className, ...props }: PopoverTitleProps) {
  return <PopoverTitlePrimitive className={cn("m-0 text-sm font-medium leading-tight", className)} {...props} />;
}

function PopoverDescription({ className, ...props }: PopoverDescriptionProps) {
  return <PopoverDescriptionPrimitive className={cn("text-sm text-muted-foreground", className)} {...props} />;
}

function PopoverArrow({ className, ...props }: PopoverArrowProps) {
  return <PopoverArrowPrimitive className={cn(popupArrowClassName, className)} {...props} />;
}

export { Popover, PopoverArrow, PopoverClose, PopoverContent, PopoverDescription, PopoverTitle, PopoverTrigger };
