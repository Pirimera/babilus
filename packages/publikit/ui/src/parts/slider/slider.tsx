"use client";

import * as React from "react";
import {
  Slider as SliderPrimitive,
  SliderControl,
  SliderIndicator,
  SliderThumb,
  SliderTrack,
} from "@ui-sdk/react/slider";

import { cn } from "@publikit/utils";

export type SliderProps<Value extends number | number[] = number | number[]> = React.ComponentProps<
  typeof SliderPrimitive<Value>
> & {
  /**
   * Accessible name of the thumbs: a string for a single thumb, or a function of the thumb's
   * index for a range ("Minimum price", "Maximum price"). Not needed inside a `Field` with a
   * `FieldLabel`. `aria-label` on the slider itself names the group, not the thumb.
   */
  thumbLabel?: string | ((index: number) => string);
};

/**
 * Thumbs are centred on their value, so the control's inline padding (half a
 * thumb) keeps the first and last positions inside the component's box.
 */
function Slider<Value extends number | number[] = number | number[]>({
  className,
  defaultValue,
  value,
  thumbLabel,
  ...props
}: SliderProps<Value>) {
  const current = value ?? defaultValue;
  const thumbCount = Array.isArray(current) ? current.length : 1;

  return (
    <SliderPrimitive
      className={cn("w-full data-[orientation=vertical]:h-full data-[orientation=vertical]:w-auto", className)}
      defaultValue={defaultValue}
      value={value}
      {...props}
    >
      <SliderControl
        className={cn(
          "relative flex w-full touch-none items-center px-1.5 py-1 select-none data-[disabled]:opacity-50",
          "data-[orientation=vertical]:h-full data-[orientation=vertical]:min-h-40 data-[orientation=vertical]:w-auto data-[orientation=vertical]:flex-col data-[orientation=vertical]:px-1 data-[orientation=vertical]:py-1.5",
        )}
      >
        <SliderTrack
          className={cn(
            "relative grow rounded-full bg-muted-foreground/25 select-none",
            "h-1 w-full",
            "data-[orientation=vertical]:h-full data-[orientation=vertical]:w-1",
          )}
        >
          <SliderIndicator
            className={cn(
              "rounded-full bg-primary select-none",
              "h-full data-[orientation=vertical]:h-auto data-[orientation=vertical]:w-full",
            )}
          />
          {/* White knob with a ring border reads on the track in both themes. */}
          {Array.from({ length: thumbCount }, (_, index) => (
            <SliderThumb
              key={index}
              index={index}
              aria-label={typeof thumbLabel === "function" ? thumbLabel(index) : thumbLabel}
              className="block size-3 shrink-0 rounded-full border border-ring bg-white ring-ring/50 transition-[color,box-shadow] select-none after:absolute after:-inset-2 hover:ring-3 has-[:focus-visible]:ring-3 data-[dragging]:ring-3 data-[disabled]:pointer-events-none data-[disabled]:opacity-50"
            />
          ))}
        </SliderTrack>
      </SliderControl>
    </SliderPrimitive>
  );
}

export { Slider };
