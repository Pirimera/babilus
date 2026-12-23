import { cn } from "@publikit/utils";

/**
 * Arrow of a tooltip, popover or hover card: a square turned 45° that straddles the content
 * edge facing the trigger. UI SDK places it along that edge and sets `data-side`; the two
 * outer edges carry the content's border. Rotation is physical, so are the borders:
 * `data-side` is the side on screen.
 */
export const popupArrowClassName = cn(
  "size-2.5 rotate-45 border-border bg-popover",
  "data-[side=top]:-bottom-[5px] data-[side=top]:border-r data-[side=top]:border-b",
  "data-[side=bottom]:-top-[5px] data-[side=bottom]:border-t data-[side=bottom]:border-l",
  "data-[side=left]:-right-[5px] data-[side=left]:border-t data-[side=left]:border-r",
  "data-[side=right]:-left-[5px] data-[side=right]:border-b data-[side=right]:border-l",
);
