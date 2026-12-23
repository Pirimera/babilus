"use client";

import * as React from "react";
import {
  ColorPicker as ColorPickerPrimitive,
  ColorPickerArea as ColorPickerAreaPrimitive,
  ColorPickerAreaCanvas as ColorPickerAreaCanvasPrimitive,
  ColorPickerAreaThumb as ColorPickerAreaThumbPrimitive,
  ColorPickerChannelInput as ColorPickerChannelInputPrimitive,
  ColorPickerEyeDropper as ColorPickerEyeDropperPrimitive,
  ColorPickerInput as ColorPickerInputPrimitive,
  ColorPickerSlider as ColorPickerSliderPrimitive,
  ColorPickerSliderThumb as ColorPickerSliderThumbPrimitive,
  ColorPickerSwatch as ColorPickerSwatchPrimitive,
  ColorPickerSwatches as ColorPickerSwatchesPrimitive,
  ColorPickerSwatchItem as ColorPickerSwatchItemPrimitive,
} from "@ui-sdk/react/color-picker";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { buttonVariants } from "../button";
import { controlStateClassName } from "../../internal/form-control-class-names";

export type {
  ColorChannel,
  ColorPickerSpace,
  ColorPickerState,
  ColorPickerValueChangeDetails,
  ColorPickerValueChangeReason,
  ColorPickerValueCommitDetails,
} from "@ui-sdk/react/color-picker";

const focusRing =
  "has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring has-[:focus-visible]:ring-offset-2 has-[:focus-visible]:ring-offset-background";

const hairline = "shadow-[inset_0_0_0_1px_rgba(0,0,0,0.10)] dark:shadow-[inset_0_0_0_1px_rgba(255,255,255,0.12)]";

export type ColorPickerProps = React.ComponentProps<typeof ColorPickerPrimitive>;

/** The root: every part below reads and writes its value. Lay the parts out freely inside it. */
function ColorPicker({ className, ...props }: ColorPickerProps) {
  return <ColorPickerPrimitive className={cn("group/color-picker", className)} {...props} />;
}

export type ColorPickerAreaProps = React.ComponentProps<typeof ColorPickerAreaPrimitive>;

/**
 * Two channels on one surface (saturation across, brightness up by default). The surface is
 * not clipped, so the thumb is never cut at the edges; clip overlays in their own layer.
 */
function ColorPickerArea({ className, ...props }: ColorPickerAreaProps) {
  return (
    <ColorPickerAreaPrimitive
      className={cn(
        "group/color-area relative aspect-[6/5] w-full cursor-crosshair touch-none select-none rounded-md bg-[image:var(--color-area-background)]",
        hairline,
        focusRing,
        "data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export type ColorPickerAreaCanvasProps = React.ComponentProps<typeof ColorPickerAreaCanvasPrimitive>;

/** Paints the area pixel by pixel, for channels no gradient draws (OKLCH chroma by lightness). */
function ColorPickerAreaCanvas({ className, ...props }: ColorPickerAreaCanvasProps) {
  return (
    <ColorPickerAreaCanvasPrimitive
      className={cn("pointer-events-none absolute inset-0 size-full rounded-[inherit]", className)}
      {...props}
    />
  );
}

export type ColorPickerAreaThumbProps = React.ComponentProps<typeof ColorPickerAreaThumbPrimitive>;

function ColorPickerAreaThumb({ className, ...props }: ColorPickerAreaThumbProps) {
  return (
    <ColorPickerAreaThumbPrimitive
      className={cn(
        "absolute size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-[var(--color-picker-color)] outline-none rtl:translate-x-1/2",
        "shadow-[0_0_0_1px_rgba(0,0,0,0.15),inset_0_0_0_1px_rgba(0,0,0,0.15),0_1.5px_4px_rgba(0,0,0,0.25)]",
        "transition-transform duration-100 ease-out group-active/color-area:scale-110",
        className,
      )}
      {...props}
    />
  );
}

export type ColorPickerSliderProps = React.ComponentProps<typeof ColorPickerSliderPrimitive>;

/** One channel's track. The alpha track paints over a checkerboard. */
function ColorPickerSlider({ className, ...props }: ColorPickerSliderProps) {
  return (
    <ColorPickerSliderPrimitive
      className={cn(
        "group/color-slider relative h-3 w-full cursor-pointer touch-none select-none rounded-full bg-[image:var(--color-slider-background)]",
        "data-[orientation=vertical]:h-full data-[orientation=vertical]:w-3",
        "data-[channel=alpha]:bg-[image:var(--color-slider-background),repeating-conic-gradient(#e6e6e6_0%_25%,#ffffff_0%_50%)] data-[channel=alpha]:bg-[length:auto,8px_8px]",
        hairline,
        focusRing,
        "data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export type ColorPickerSliderThumbProps = React.ComponentProps<typeof ColorPickerSliderThumbPrimitive>;

/** A white knob; put a dot inside it (`children`) to show the channel's color. */
function ColorPickerSliderThumb({ className, ...props }: ColorPickerSliderThumbProps) {
  return (
    <ColorPickerSliderThumbPrimitive
      className={cn(
        "top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full bg-white outline-none rtl:translate-x-1/2",
        "data-[orientation=vertical]:top-auto data-[orientation=vertical]:left-1/2 data-[orientation=vertical]:translate-y-1/2 rtl:data-[orientation=vertical]:-translate-x-1/2",
        "shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_1px_3px_rgba(0,0,0,0.16)]",
        "transition-transform duration-100 ease-out group-hover/color-slider:scale-110 group-active/color-slider:scale-110",
        className,
      )}
      {...props}
    />
  );
}

const fieldClassName =
  "flex h-8 w-full min-w-0 rounded-md border border-input bg-background px-2 py-1 text-sm tabular-nums ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2";

export type ColorPickerInputProps = React.ComponentProps<typeof ColorPickerInputPrimitive>;

/** Reads any CSS color on Enter or blur; text that isn't one goes back to the value. */
function ColorPickerInput({ className, ...props }: ColorPickerInputProps) {
  return (
    <ColorPickerInputPrimitive
      spellCheck={false}
      autoComplete="off"
      className={cn(fieldClassName, "font-mono", controlStateClassName, className)}
      {...props}
    />
  );
}

export type ColorPickerChannelInputProps = React.ComponentProps<typeof ColorPickerChannelInputPrimitive>;

/** One channel as a number, in the units people read it in (degrees, percent, 0–255). */
function ColorPickerChannelInput({ className, ...props }: ColorPickerChannelInputProps) {
  return (
    <ColorPickerChannelInputPrimitive
      className={cn(
        fieldClassName,
        "[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none",
        controlStateClassName,
        className,
      )}
      {...props}
    />
  );
}

export type ColorPickerSwatchProps = React.ComponentProps<typeof ColorPickerSwatchPrimitive>;

/** The current color over a checkerboard, so alpha shows. */
function ColorPickerSwatch({ className, ...props }: ColorPickerSwatchProps) {
  return (
    <ColorPickerSwatchPrimitive
      className={cn(
        "size-8 shrink-0 rounded-md bg-[image:linear-gradient(var(--color-picker-color),var(--color-picker-color)),repeating-conic-gradient(#e6e6e6_0%_25%,#ffffff_0%_50%)] bg-[length:auto,8px_8px]",
        hairline,
        className,
      )}
      {...props}
    />
  );
}

export type ColorPickerEyeDropperProps = React.ComponentProps<typeof ColorPickerEyeDropperPrimitive>;

/** Picks a color from the screen. Hidden where the browser has no EyeDropper API. */
function ColorPickerEyeDropper({ className, children, ...props }: ColorPickerEyeDropperProps) {
  const { eyeDropper } = useUiLabels();
  return (
    <ColorPickerEyeDropperPrimitive
      aria-label={eyeDropper}
      className={cn(buttonVariants({ variant: "ghost", size: "icon-sm" }), "data-[unsupported]:hidden", className)}
      {...props}
    >
      {children ?? <EyeDropperIcon />}
    </ColorPickerEyeDropperPrimitive>
  );
}

function EyeDropperIcon() {
  return (
    <svg
      aria-hidden
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      className="size-4"
    >
      <path d="m2 22 1-1h3l9-9" />
      <path d="M3 21v-3l9-9" />
      <path d="m15 6 3.4-3.4a2.1 2.1 0 1 1 3 3L18 9l.4.4a2.1 2.1 0 1 1-3 3l-3.8-3.8a2.1 2.1 0 1 1 3-3l.4.4Z" />
    </svg>
  );
}

export type ColorPickerSwatchesProps = React.ComponentProps<typeof ColorPickerSwatchesPrimitive>;

/** Preset colors as one tab stop; arrow keys move between them. Name it with `aria-label`. */
function ColorPickerSwatches({ className, ...props }: ColorPickerSwatchesProps) {
  return <ColorPickerSwatchesPrimitive className={cn("flex flex-wrap gap-1.5", className)} {...props} />;
}

export type ColorPickerSwatchItemProps = React.ComponentProps<typeof ColorPickerSwatchItemPrimitive>;

function ColorPickerSwatchItem({ className, ...props }: ColorPickerSwatchItemProps) {
  return (
    <ColorPickerSwatchItemPrimitive
      className={cn(
        "size-[22px] shrink-0 cursor-pointer rounded-[5px] bg-[image:linear-gradient(var(--color-picker-color),var(--color-picker-color)),repeating-conic-gradient(#e6e6e6_0%_25%,#ffffff_0%_50%)] bg-[length:auto,8px_8px] outline-none transition-transform",
        hairline,
        "hover:scale-110 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background",
        "data-[selected]:ring-2 data-[selected]:ring-primary data-[selected]:ring-offset-1 data-[selected]:ring-offset-background",
        "data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export {
  ColorPicker,
  ColorPickerArea,
  ColorPickerAreaCanvas,
  ColorPickerAreaThumb,
  ColorPickerChannelInput,
  ColorPickerEyeDropper,
  ColorPickerInput,
  ColorPickerSlider,
  ColorPickerSliderThumb,
  ColorPickerSwatch,
  ColorPickerSwatches,
  ColorPickerSwatchItem,
};
