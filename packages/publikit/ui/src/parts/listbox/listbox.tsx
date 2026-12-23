"use client";

import * as React from "react";
import {
  Listbox as ListboxPrimitive,
  ListboxGroup as ListboxGroupPrimitive,
  ListboxGroupLabel as ListboxGroupLabelPrimitive,
  ListboxItem as ListboxItemPrimitive,
  ListboxItemIcon as ListboxItemIconPrimitive,
  ListboxItemIndicator as ListboxItemIndicatorPrimitive,
  ListboxSeparator as ListboxSeparatorPrimitive,
  type ListboxProps,
} from "@ui-sdk/react/listbox";
import { Check } from "lucide-react";

import { cn } from "@publikit/utils";
import { menuLabelClassName, menuSeparatorClassName } from "../../internal/menu-class-names";

export type {
  ListboxController,
  ListboxProps,
  ListboxValue,
  ListboxValueChangeReason,
  ListHighlightDetails,
} from "@ui-sdk/react/listbox";

/**
 * An always-visible list to choose one option from, or several. One tab stop; arrow keys,
 * Home / End and typing move between options. Give it a height to scroll.
 */
function Listbox<T = string, Multiple extends boolean | undefined = false>(props: ListboxProps<T, Multiple>) {
  // Spread whole: destructuring drops the single / multiple value union.
  return (
    <ListboxPrimitive<T, Multiple>
      {...props}
      className={cn(
        "flex scroll-py-1 flex-col gap-px overflow-y-auto rounded-md border bg-background p-1 text-sm outline-none",
        "no-scrollbar data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        props.className,
      )}
    />
  );
}

export type ListboxItemProps<T = string> = Parameters<typeof ListboxItemPrimitive<T>>[0];

/**
 * An option. Selection (`data-selected`) and keyboard focus (`data-highlighted`) are drawn
 * apart, because with `activation="manual"` they sit on different options.
 */
function ListboxItem<T = string>({ className, ...props }: ListboxItemProps<T>) {
  return (
    <ListboxItemPrimitive<T>
      className={cn(
        "relative flex cursor-default select-none items-center gap-2 rounded-sm px-2 py-1.5 text-start outline-none transition-colors",
        "hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
        "data-[selected]:bg-accent data-[selected]:text-accent-foreground",
        "data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        "[&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
        className,
      )}
      {...props}
    />
  );
}

export type ListboxItemIndicatorProps = React.ComponentProps<typeof ListboxItemIndicatorPrimitive>;

/** The check at the item's inline end while it is selected. Defaults to a check icon. */
function ListboxItemIndicator({ className, children, ...props }: ListboxItemIndicatorProps) {
  return (
    <ListboxItemIndicatorPrimitive
      className={cn("ms-auto flex size-4 items-center justify-center", className)}
      {...props}
    >
      {children ?? <Check aria-hidden />}
    </ListboxItemIndicatorPrimitive>
  );
}

export type ListboxItemIconProps = React.ComponentProps<typeof ListboxItemIconPrimitive>;

/** An icon inside an item, skipped by screen readers and typeahead. `mirror` flips it in RTL. */
function ListboxItemIcon({ className, ...props }: ListboxItemIconProps) {
  return (
    <ListboxItemIconPrimitive
      className={cn("flex shrink-0 items-center text-muted-foreground rtl:data-[mirror]:-scale-x-100", className)}
      {...props}
    />
  );
}

export type ListboxGroupProps = React.ComponentProps<typeof ListboxGroupPrimitive>;

function ListboxGroup({ className, ...props }: ListboxGroupProps) {
  return <ListboxGroupPrimitive className={cn("flex flex-col gap-px", className)} {...props} />;
}

export type ListboxGroupLabelProps = React.ComponentProps<typeof ListboxGroupLabelPrimitive>;

function ListboxGroupLabel({ className, ...props }: ListboxGroupLabelProps) {
  return <ListboxGroupLabelPrimitive className={cn(menuLabelClassName, className)} {...props} />;
}

export type ListboxSeparatorProps = React.ComponentProps<typeof ListboxSeparatorPrimitive>;

function ListboxSeparator({ className, ...props }: ListboxSeparatorProps) {
  return <ListboxSeparatorPrimitive className={cn(menuSeparatorClassName, className)} {...props} />;
}

export {
  Listbox,
  ListboxGroup,
  ListboxGroupLabel,
  ListboxItem,
  ListboxItemIcon,
  ListboxItemIndicator,
  ListboxSeparator,
};
