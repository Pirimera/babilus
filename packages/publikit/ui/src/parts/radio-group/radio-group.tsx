"use client";

import * as React from "react";
import { Radio, RadioGroup as RadioGroupPrimitive, RadioIndicator } from "@ui-sdk/react/radio";

import { cn } from "@publikit/utils";
import { choiceStateClassName } from "../../internal/form-control-class-names";

type RadioGroupPrimitiveProps<T extends string> = React.ComponentProps<typeof RadioGroupPrimitive<T>>;
type RadioGroupValueChangeDetails<T extends string> = Parameters<
  NonNullable<RadioGroupPrimitiveProps<T>["onValueChange"]>
>[1];

export type RadioGroupProps<T extends string = string> = Omit<RadioGroupPrimitiveProps<T>, "onValueChange"> & {
  /** Runs when a radio is checked. A reset to no selection (`null`) is not reported. */
  onValueChange?: (value: T, details: RadioGroupValueChangeDetails<T>) => void;
};
export type RadioGroupItemProps = React.ComponentProps<typeof Radio>;

function RadioGroup<T extends string = string>({ className, onValueChange, ...props }: RadioGroupProps<T>) {
  return (
    <RadioGroupPrimitive<T>
      className={cn("grid w-full gap-2", className)}
      {...props}
      onValueChange={
        onValueChange &&
        ((value, details) => {
          if (value !== null) onValueChange(value, details);
        })
      }
    />
  );
}

function RadioGroupItem({ className, ...props }: RadioGroupItemProps) {
  return (
    <Radio
      className={cn(
        "group/radio-group-item peer relative flex aspect-square size-4 shrink-0 rounded-full border border-input outline-none after:absolute after:-inset-x-3 after:-inset-y-2 focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 data-[checked]:border-primary data-[checked]:bg-primary data-[checked]:text-primary-foreground dark:bg-input/30 dark:data-[checked]:bg-primary",
        choiceStateClassName,
        className,
      )}
      {...props}
    >
      <RadioIndicator className="flex size-4 items-center justify-center">
        <span className="absolute top-1/2 left-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary-foreground" />
      </RadioIndicator>
    </Radio>
  );
}

export { RadioGroup, RadioGroupItem };
