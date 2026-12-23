import * as React from "react";
import {
  HoverCard as HoverCardPrimitive,
  HoverCardArrow as HoverCardArrowPrimitive,
  HoverCardContent as HoverCardContentPrimitive,
  HoverCardTrigger as HoverCardTriggerPrimitive,
} from "@ui-sdk/react/hover-card";

import { cn } from "@publikit/utils";
import { popupArrowClassName } from "../../internal/popup-arrow-class-name";

export type HoverCardProps = React.ComponentProps<typeof HoverCardPrimitive>;
export type HoverCardTriggerProps = React.ComponentProps<typeof HoverCardTriggerPrimitive>;
export type HoverCardContentProps = React.ComponentProps<typeof HoverCardContentPrimitive>;
export type HoverCardArrowProps = React.ComponentProps<typeof HoverCardArrowPrimitive>;

const HoverCard = HoverCardPrimitive;

function HoverCardTrigger(props: HoverCardTriggerProps) {
  return <HoverCardTriggerPrimitive {...props} />;
}

function HoverCardContent({
  className,
  side = "bottom",
  align = "center",
  sideOffset = 4,
  alignOffset = 0,
  ...props
}: HoverCardContentProps) {
  return (
    <HoverCardContentPrimitive
      side={side}
      align={align}
      sideOffset={sideOffset}
      alignOffset={alignOffset}
      className={cn(
        "m-0 w-64 origin-(--transform-origin) rounded-lg border bg-popover p-2.5 text-sm text-popover-foreground shadow-md outline-hidden transition-[opacity,scale] duration-150 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 data-[ending-style]:scale-95 data-[ending-style]:opacity-0 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}

function HoverCardArrow({ className, ...props }: HoverCardArrowProps) {
  return <HoverCardArrowPrimitive className={cn(popupArrowClassName, className)} {...props} />;
}

export { HoverCard, HoverCardArrow, HoverCardContent, HoverCardTrigger };
