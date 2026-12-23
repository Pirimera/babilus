import * as React from "react";
import {
  NavigationMenu as NavigationMenuPrimitive,
  NavigationMenuContent as NavigationMenuContentPrimitive,
  NavigationMenuIndicator as NavigationMenuIndicatorPrimitive,
  NavigationMenuItem as NavigationMenuItemPrimitive,
  NavigationMenuLink as NavigationMenuLinkPrimitive,
  NavigationMenuLinkIcon as NavigationMenuLinkIconPrimitive,
  NavigationMenuList as NavigationMenuListPrimitive,
  NavigationMenuTrigger as NavigationMenuTriggerPrimitive,
  NavigationMenuViewport as NavigationMenuViewportPrimitive,
} from "@ui-sdk/react/navigation-menu";
import { ChevronDown } from "lucide-react";

import { cn } from "@publikit/utils";
import type { WithNodeChildren } from "../../internal/node-children";
import { navigationMenuTriggerStyle } from "./navigation-menu-trigger-style";

type NavigationMenuViewportProps = React.ComponentProps<typeof NavigationMenuViewportPrimitive>;
/**
 * The menu renders its own viewport (the box the open panel shows in); `side`, `sideOffset`,
 * `align` and `viewportClassName` place and style it.
 */
export type NavigationMenuProps = WithNodeChildren<React.ComponentProps<typeof NavigationMenuPrimitive>> &
  Pick<NavigationMenuViewportProps, "align" | "side" | "sideOffset"> & { viewportClassName?: string };
export type NavigationMenuListProps = React.ComponentProps<typeof NavigationMenuListPrimitive>;
export type NavigationMenuItemProps = React.ComponentProps<typeof NavigationMenuItemPrimitive>;
export type NavigationMenuTriggerProps = WithNodeChildren<React.ComponentProps<typeof NavigationMenuTriggerPrimitive>>;
export type NavigationMenuContentProps = React.ComponentProps<typeof NavigationMenuContentPrimitive>;
export type NavigationMenuLinkProps = React.ComponentProps<typeof NavigationMenuLinkPrimitive>;
export type NavigationMenuIndicatorProps = React.ComponentProps<typeof NavigationMenuIndicatorPrimitive>;
export type NavigationMenuLinkIconProps = React.ComponentProps<typeof NavigationMenuLinkIconPrimitive>;

function NavigationMenu({
  align = "start",
  side,
  sideOffset,
  viewportClassName,
  className,
  children,
  ...props
}: NavigationMenuProps) {
  return (
    <NavigationMenuPrimitive
      className={cn("group/navigation-menu relative flex max-w-max flex-1 items-center justify-center", className)}
      {...props}
    >
      {children}
      <NavigationMenuViewport align={align} side={side} sideOffset={sideOffset} className={viewportClassName} />
    </NavigationMenuPrimitive>
  );
}

function NavigationMenuList({ className, ...props }: NavigationMenuListProps) {
  return (
    <NavigationMenuListPrimitive
      className={cn("group m-0 flex flex-1 list-none items-center justify-center gap-0 p-0", className)}
      {...props}
    />
  );
}

function NavigationMenuItem({ className, ...props }: NavigationMenuItemProps) {
  return <NavigationMenuItemPrimitive className={cn("relative", className)} {...props} />;
}

function NavigationMenuTrigger({ className, children, ...props }: NavigationMenuTriggerProps) {
  return (
    <NavigationMenuTriggerPrimitive className={cn(navigationMenuTriggerStyle(), "group", className)} {...props}>
      {children}{" "}
      <ChevronDown
        className="relative top-px ms-1 size-3 transition duration-300 group-data-[open]/navigation-menu-trigger:rotate-180"
        aria-hidden="true"
      />
    </NavigationMenuTriggerPrimitive>
  );
}

function NavigationMenuContent({ className, ...props }: NavigationMenuContentProps) {
  return (
    <NavigationMenuContentPrimitive
      className={cn(
        "absolute start-0 top-0 max-h-(--panel-height) w-max overflow-y-auto p-1 transition-[opacity,translate] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] data-[starting-style]:opacity-0 data-[ending-style]:opacity-0 data-[motion=from-end]:data-[starting-style]:translate-x-12 data-[motion=to-end]:data-[ending-style]:translate-x-12 data-[motion=from-start]:data-[starting-style]:-translate-x-12 data-[motion=to-start]:data-[ending-style]:-translate-x-12 rtl:data-[motion=from-end]:data-[starting-style]:-translate-x-12 rtl:data-[motion=to-end]:data-[ending-style]:-translate-x-12 rtl:data-[motion=from-start]:data-[starting-style]:translate-x-12 rtl:data-[motion=to-start]:data-[ending-style]:translate-x-12 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}

function NavigationMenuViewport({
  className,
  side = "bottom",
  sideOffset = 8,
  align = "start",
  ...props
}: NavigationMenuViewportProps) {
  return (
    <NavigationMenuViewportPrimitive
      side={side}
      sideOffset={sideOffset}
      align={align}
      className={cn(
        "relative m-0 h-(--viewport-height) w-(--viewport-width) origin-(--transform-origin) overflow-hidden rounded-lg border-0 bg-popover p-0 text-popover-foreground shadow ring-1 ring-foreground/10 [--panel-height:var(--available-height)] transition-[opacity,scale,width,height,left,top] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] data-[starting-style]:scale-90 data-[starting-style]:opacity-0 data-[ending-style]:scale-90 data-[ending-style]:opacity-0 data-[ending-style]:duration-150 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}

function NavigationMenuLink({ className, ...props }: NavigationMenuLinkProps) {
  return (
    <NavigationMenuLinkPrimitive
      className={cn(
        "flex items-center gap-2 rounded-md p-2 text-sm transition-all outline-none hover:bg-muted focus:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-1 data-[current]:bg-muted/50 data-[current]:hover:bg-muted data-[current]:focus:bg-muted [&_svg:not([class*='size-'])]:size-4",
        className,
      )}
      {...props}
    />
  );
}

/** A link's leading icon; screen readers skip it, so it never joins the link's name. */
function NavigationMenuLinkIcon({ className, ...props }: NavigationMenuLinkIconProps) {
  return <NavigationMenuLinkIconPrimitive className={cn("shrink-0", className)} {...props} />;
}

function NavigationMenuIndicator({ className, ...props }: NavigationMenuIndicatorProps) {
  return (
    <NavigationMenuIndicatorPrimitive
      className={cn(
        "absolute top-full left-(--active-item-left) right-(--active-item-right) z-1 flex h-1.5 items-end justify-center overflow-hidden transition-opacity data-[closed]:opacity-0",
        className,
      )}
      {...props}
    >
      <div className="relative top-[60%] h-2 w-2 rotate-45 rounded-tl-sm bg-border shadow-md" />
    </NavigationMenuIndicatorPrimitive>
  );
}

export {
  NavigationMenu,
  NavigationMenuContent,
  NavigationMenuIndicator,
  NavigationMenuItem,
  NavigationMenuLink,
  NavigationMenuLinkIcon,
  NavigationMenuList,
  NavigationMenuTrigger,
};
