import { mergeProps, renderElement, type PartProps } from "@ui-sdk/react/primitive";
import type { VariantProps } from "class-variance-authority";

import { cn } from "@publikit/utils";
import { pillVariants } from "./pill-variants";

export type PillProps = PartProps<"div"> & VariantProps<typeof pillVariants>;

/**
 * Text label in a rounded pill (a status, a capability, a plan name). Pass `render` to make
 * it a link or a button (`render={<a href="…" />}`); only then does it react to hover.
 * For counts, `99+` formatting and badges pinned to an icon corner use `Badge`.
 */
function Pill({ className, variant, render, ...props }: PillProps) {
  return renderElement(
    "div",
    mergeProps({ "data-slot": "pill", className: cn(pillVariants({ variant }), className) }, props),
    render,
  );
}

export { Pill };
