"use client";

import * as React from "react";
import { Toggle as TogglePrimitive } from "@ui-sdk/react/toggle";
import type { VariantProps } from "class-variance-authority";

import { cn } from "@publikit/utils";
import { toggleVariants } from "./toggle-variants";

export type ToggleProps = React.ComponentProps<typeof TogglePrimitive> & VariantProps<typeof toggleVariants>;

function Toggle({ className, variant = "default", size = "default", ...props }: ToggleProps) {
  return <TogglePrimitive className={cn(toggleVariants({ variant, size, className }))} {...props} />;
}

export { Toggle };
