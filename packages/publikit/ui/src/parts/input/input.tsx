import * as React from "react";
import { Input as InputPrimitive } from "@ui-sdk/react/input";

import { cn } from "@publikit/utils";
import { controlStateClassName } from "../../internal/form-control-class-names";

export type InputProps = React.ComponentProps<typeof InputPrimitive> & {
  /**
   * `default` is the bordered 40px box. `ghost` has no box, padding or focus ring and takes
   * the size and font of the text around it: for a value edited in place, like a title in a
   * card header. Give a ghost input a width (`w-24`, `flex-1`) and an accessible name.
   */
  variant?: "default" | "ghost";
};

const inputVariantClassName = {
  default:
    "flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-base ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium file:text-foreground placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 md:text-sm",
  ghost: "min-w-0 bg-transparent outline-none placeholder:text-muted-foreground",
} as const;

function Input({ className, variant = "default", ...props }: InputProps) {
  return (
    <InputPrimitive
      data-variant={variant}
      className={cn(inputVariantClassName[variant], controlStateClassName, className)}
      {...props}
    />
  );
}

export { Input };
