import * as React from "react"
import { mergeProps, renderElement, type PartProps } from "@ui-sdk/react/primitive"
import type { VariantProps } from "class-variance-authority"

import { cn } from "@publikit/utils"
import { markerVariants } from "./marker-variants"

function Marker({
  className,
  variant = "default",
  render,
  ...props
}: PartProps<"div"> & VariantProps<typeof markerVariants>) {
  return renderElement(
    "div",
    mergeProps(
      {
        "data-slot": "marker",
        "data-variant": variant,
        className: cn(markerVariants({ variant, className })),
      },
      props
    ),
    render
  )
}

/** Decorative by default (`aria-hidden`). For an icon that carries meaning pass `aria-hidden={false}` and `aria-label`. */
function MarkerIcon({ className, ...props }: React.ComponentProps<"span">) {
  return (
    <span
      data-slot="marker-icon"
      aria-hidden="true"
      className={cn(
        "size-4 shrink-0 [&_svg:not([class*='size-'])]:size-4",
        className
      )}
      {...props}
    />
  )
}

function MarkerContent({ className, ...props }: React.ComponentProps<"span">) {
  return (
    <span
      data-slot="marker-content"
      className={cn(
        "min-w-0 wrap-break-word group-data-[variant=separator]/marker:flex-none group-data-[variant=separator]/marker:text-center *:[a]:underline *:[a]:underline-offset-3 *:[a]:hover:text-foreground",
        className
      )}
      {...props}
    />
  )
}

export { Marker, MarkerIcon, MarkerContent }

export type MarkerProps = React.ComponentProps<typeof Marker>;
export type MarkerIconProps = React.ComponentProps<typeof MarkerIcon>;
export type MarkerContentProps = React.ComponentProps<typeof MarkerContent>;
