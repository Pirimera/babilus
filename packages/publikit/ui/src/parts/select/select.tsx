import * as React from "react";
import {
  Select as SelectPrimitive,
  SelectClear as SelectClearPrimitive,
  SelectContent as SelectContentPrimitive,
  SelectGroup as SelectGroupPrimitive,
  SelectGroupLabel as SelectGroupLabelPrimitive,
  SelectItem as SelectItemPrimitive,
  SelectItemIndicator,
  SelectSeparator as SelectSeparatorPrimitive,
  SelectTrigger as SelectTriggerPrimitive,
  SelectValue as SelectValuePrimitive,
  type SelectProps,
} from "@ui-sdk/react/select";
import { Check, ChevronDown, X } from "lucide-react";

import { cn } from "@publikit/utils";
import { controlStateClassName } from "../../internal/form-control-class-names";
import { menuIndicatorClassName, menuIndicatorItemClassName, menuLabelClassName, menuSeparatorClassName } from "../../internal/menu-class-names";
import type { WithNodeChildren } from "../../internal/node-children";
import { useUiLabels } from "../../labels/ui-labels-context";
import { buttonVariants } from "../button";

export type { SelectProps };
/** Trigger shape. `pill` is a compact rounded-full trigger for filter bars, like the other pill controls. */
export type SelectTriggerVariant = "default" | "pill";
export type SelectTriggerProps = WithNodeChildren<React.ComponentProps<typeof SelectTriggerPrimitive>> & {
  /** `default` is 40px tall like `Input`; `sm` is 32px for toolbars and filters. */
  size?: "sm" | "default";
  /** `pill` is always 32px tall. */
  variant?: SelectTriggerVariant;
};
export type SelectValueProps = React.ComponentProps<typeof SelectValuePrimitive>;
export type SelectContentProps = React.ComponentProps<typeof SelectContentPrimitive>;
export type SelectItemProps = WithNodeChildren<React.ComponentProps<typeof SelectItemPrimitive>>;
export type SelectGroupProps = React.ComponentProps<typeof SelectGroupPrimitive>;
export type SelectLabelProps = React.ComponentProps<typeof SelectGroupLabelPrimitive>;
export type SelectSeparatorProps = React.ComponentProps<typeof SelectSeparatorPrimitive>;
export type SelectClearProps = React.ComponentProps<typeof SelectClearPrimitive>;

const Select = SelectPrimitive;

const SelectGroup = SelectGroupPrimitive;

const SelectValue = SelectValuePrimitive;

function SelectTrigger({ className, children, size = "default", variant = "default", ...props }: SelectTriggerProps) {
  return (
    <SelectTriggerPrimitive
      data-size={variant === "pill" ? "sm" : size}
      data-variant={variant}
      className={cn(
        "flex h-10 w-full items-center gap-2 rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 data-[size=sm]:h-8 data-[size=sm]:px-2.5 data-[placeholder]:text-muted-foreground [&>span]:line-clamp-1 [&>span]:text-start",
        variant === "pill" &&
          "rounded-full px-3 focus-visible:border-primary focus-visible:ring-0 focus-visible:ring-offset-0",
        controlStateClassName,
        className,
      )}
      {...props}
    >
      {children}
      <ChevronDown className="ms-auto h-4 w-4 shrink-0 opacity-50" aria-hidden="true" />
    </SelectTriggerPrimitive>
  );
}

/**
 * Returns the select to "nothing selected" (`null`). Place it beside the trigger, never
 * inside it; it shows only while there is a value. Prefer it to a sentinel "none" item.
 */
function SelectClear({ className, children, "aria-label": ariaLabel, ...props }: SelectClearProps) {
  const labels = useUiLabels();
  return (
    <SelectClearPrimitive
      aria-label={ariaLabel ?? labels.clear}
      className={cn(
        buttonVariants({ variant: "ghost", size: "icon" }),
        "h-8 w-8 shrink-0 text-muted-foreground data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    >
      {children ?? <X className="h-4 w-4" aria-hidden="true" />}
    </SelectClearPrimitive>
  );
}

function SelectContent({ className, sideOffset = 4, ...props }: SelectContentProps) {
  return (
    <SelectContentPrimitive
      sideOffset={sideOffset}
      className={cn(
        "m-0 max-h-[min(24rem,var(--available-height))] min-w-[max(8rem,var(--anchor-width))] origin-[var(--transform-origin)] overflow-y-auto rounded-md border bg-popover p-1 text-popover-foreground shadow-md transition-[opacity,scale] duration-150 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 data-[ending-style]:scale-95 data-[ending-style]:opacity-0 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}

/**
 * Names a `SelectGroup` inside the popup, like a menu label. The select itself is named by a
 * `Label` / `FieldLabel` (or `aria-label` on the trigger).
 */
function SelectLabel({ className, ...props }: SelectLabelProps) {
  return <SelectGroupLabelPrimitive className={cn(menuLabelClassName, "ps-8", className)} {...props} />;
}

function SelectItem({ className, children, ...props }: SelectItemProps) {
  return (
    <SelectItemPrimitive
      className={cn(
        menuIndicatorItemClassName,
        "w-full",
        className,
      )}
      {...props}
    >
      <span className={menuIndicatorClassName}>
        <SelectItemIndicator>
          <Check aria-hidden="true" />
        </SelectItemIndicator>
      </span>
      {children}
    </SelectItemPrimitive>
  );
}

function SelectSeparator({ className, ...props }: SelectSeparatorProps) {
  return <SelectSeparatorPrimitive className={cn(menuSeparatorClassName, className)} {...props} />;
}

export {
  Select,
  SelectClear,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
};
