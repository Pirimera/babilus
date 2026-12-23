"use client";

import * as React from "react";
import {
  Toolbar as ToolbarPrimitive,
  ToolbarButton as ToolbarButtonPrimitive,
  ToolbarGroup as ToolbarGroupPrimitive,
  ToolbarSeparator as ToolbarSeparatorPrimitive,
} from "@ui-sdk/react/toolbar";

import { cn } from "@publikit/utils";

export type { ToolbarController } from "@ui-sdk/react/toolbar";

export type ToolbarProps = React.ComponentProps<typeof ToolbarPrimitive>;

/**
 * One tab stop for a row of controls; arrow keys move between them. Toggles and toggle
 * groups join on their own; menu triggers join through `ToolbarButton` (`render`).
 */
function Toolbar({ className, ...props }: ToolbarProps) {
  return (
    <ToolbarPrimitive
      className={cn("flex items-center gap-0.5 data-[orientation=vertical]:flex-col", className)}
      {...props}
    />
  );
}

export type ToolbarButtonProps = React.ComponentProps<typeof ToolbarButtonPrimitive>;

function ToolbarButton({ className, ...props }: ToolbarButtonProps) {
  return (
    <ToolbarButtonPrimitive
      className={cn(
        "inline-flex h-7 min-w-7 items-center justify-center gap-1 rounded-md px-1.5 text-sm text-muted-foreground outline-none transition-colors",
        "hover:bg-muted hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50",
        "data-[disabled]:pointer-events-none data-[disabled]:opacity-50 data-[open]:bg-muted data-[open]:text-foreground",
        "[&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
        className,
      )}
      {...props}
    />
  );
}

export type ToolbarGroupProps = React.ComponentProps<typeof ToolbarGroupPrimitive>;

function ToolbarGroup({ className, ...props }: ToolbarGroupProps) {
  return <ToolbarGroupPrimitive className={cn("flex items-center gap-0.5", className)} {...props} />;
}

export type ToolbarSeparatorProps = React.ComponentProps<typeof ToolbarSeparatorPrimitive>;

function ToolbarSeparator({ className, ...props }: ToolbarSeparatorProps) {
  return (
    <ToolbarSeparatorPrimitive
      className={cn(
        "mx-1 h-4 w-px shrink-0 bg-border data-[orientation=horizontal]:mx-0 data-[orientation=horizontal]:my-1 data-[orientation=horizontal]:h-px data-[orientation=horizontal]:w-4",
        className,
      )}
      {...props}
    />
  );
}

export { Toolbar, ToolbarButton, ToolbarGroup, ToolbarSeparator };
