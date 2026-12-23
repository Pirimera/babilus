"use client";

import * as React from "react";
import { Toggle as TogglePrimitive, ToggleGroup as ToggleGroupPrimitive } from "@ui-sdk/react/toggle";
import { type VariantProps } from "class-variance-authority";

import { cn } from "@publikit/utils";
import { toggleVariants } from "../toggle";

const ToggleGroupContext = React.createContext<
  VariantProps<typeof toggleVariants> & {
    spacing?: number;
    orientation?: "horizontal" | "vertical";
  }
>({
  spacing: 2,
  orientation: "horizontal",
});

export type ToggleGroupItemProps = React.ComponentProps<typeof TogglePrimitive> & VariantProps<typeof toggleVariants>;

type ToggleGroupSharedProps = Omit<
  React.ComponentProps<typeof ToggleGroupPrimitive>,
  "value" | "defaultValue" | "onValueChange" | "multiple" | "children"
> &
  VariantProps<typeof toggleVariants> & {
    spacing?: number;
    children?: React.ReactNode;
  };

export type ToggleGroupSingleProps = ToggleGroupSharedProps & {
  /** Alias for `multiple={false}`. */
  type?: "single";
  multiple?: false;
  value?: string;
  defaultValue?: string;
  /** Receives an empty string when the active item is deselected. */
  onValueChange?: (value: string) => void;
};

export type ToggleGroupMultipleProps = ToggleGroupSharedProps & {
  /** Alias for `multiple`. */
  type?: "multiple";
  multiple?: true;
  value?: readonly string[];
  defaultValue?: readonly string[];
  onValueChange?: (value: string[]) => void;
};

/** Implementation signature: not visible to callers, which see the overloads below. */
type ToggleGroupBaseProps = ToggleGroupSharedProps & {
  type?: "single" | "multiple";
  multiple?: boolean;
  value?: string | readonly string[];
  defaultValue?: string | readonly string[];
  onValueChange?: ((value: string) => void) | ((value: string[]) => void);
};

function toGroupValue(value: string | readonly string[] | undefined, multiple: boolean): string[] | undefined {
  if (value == null) return undefined;
  if (typeof value !== "string") return [...value];
  if (multiple) return value ? [value] : [];
  return value === "" ? [] : [value];
}

function ToggleGroup(props: ToggleGroupSingleProps): React.JSX.Element;
function ToggleGroup(props: ToggleGroupMultipleProps): React.JSX.Element;
function ToggleGroup({
  className,
  variant,
  size,
  spacing = 2,
  orientation = "horizontal",
  type = "single",
  multiple: multipleProp,
  value,
  defaultValue,
  onValueChange,
  children,
  style,
  ...props
}: ToggleGroupBaseProps) {
  const multiple = multipleProp ?? type === "multiple";

  return (
    <ToggleGroupPrimitive
      data-variant={variant}
      data-size={size}
      data-spacing={spacing}
      multiple={multiple}
      orientation={orientation}
      value={toGroupValue(value, multiple)}
      defaultValue={toGroupValue(defaultValue, multiple)}
      onValueChange={(groupValue) => {
        if (!onValueChange) return;
        // The overloads pair `multiple` with the matching callback shape.
        if (multiple) {
          (onValueChange as (value: string[]) => void)(groupValue);
          return;
        }
        (onValueChange as (value: string) => void)(groupValue[0] ?? "");
      }}
      style={
        {
          ...style,
          ["--gap" as string]: spacing,
          gap: "calc(var(--spacing, 0.25rem) * var(--gap))",
        } as React.CSSProperties
      }
      className={cn(
        "group/toggle-group flex w-fit flex-row items-center rounded-lg data-[size=sm]:rounded-[min(var(--radius-md),10px)] data-[orientation=vertical]:flex-col data-[orientation=vertical]:items-stretch",
        className,
      )}
      {...props}
    >
      <ToggleGroupContext.Provider value={{ variant, size, spacing, orientation }}>
        {children}
      </ToggleGroupContext.Provider>
    </ToggleGroupPrimitive>
  );
}

/** An item's own `variant` / `size` win over the group's; the group's win over the defaults. */
function ToggleGroupItem({ className, children, variant: variantProp, size: sizeProp, ...props }: ToggleGroupItemProps) {
  const context = React.useContext(ToggleGroupContext);
  const variant = variantProp ?? context.variant ?? "default";
  const size = sizeProp ?? context.size ?? "default";

  return (
    <TogglePrimitive
      data-variant={variant}
      data-size={size}
      data-spacing={context.spacing}
      className={cn(
        "shrink-0 focus:z-10 focus-visible:z-10 group-data-[spacing=0]/toggle-group:rounded-none group-data-[spacing=0]/toggle-group:px-2 group-data-[spacing=0]/toggle-group:has-data-[icon=inline-end]:pe-1.5 group-data-[spacing=0]/toggle-group:has-data-[icon=inline-start]:ps-1.5 group-data-[orientation=horizontal]/toggle-group:data-[spacing=0]:first:rounded-s-lg group-data-[orientation=vertical]/toggle-group:data-[spacing=0]:first:rounded-t-lg group-data-[orientation=horizontal]/toggle-group:data-[spacing=0]:last:rounded-e-lg group-data-[orientation=vertical]/toggle-group:data-[spacing=0]:last:rounded-b-lg group-data-[orientation=horizontal]/toggle-group:data-[spacing=0]:data-[variant=outline]:border-s-0 group-data-[orientation=vertical]/toggle-group:data-[spacing=0]:data-[variant=outline]:border-t-0 group-data-[orientation=horizontal]/toggle-group:data-[spacing=0]:data-[variant=outline]:first:border-s group-data-[orientation=vertical]/toggle-group:data-[spacing=0]:data-[variant=outline]:first:border-t",
        toggleVariants({ variant, size }),
        className,
      )}
      {...props}
    >
      {children}
    </TogglePrimitive>
  );
}

export { ToggleGroup, ToggleGroupItem };
