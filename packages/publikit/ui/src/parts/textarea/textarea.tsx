import * as React from "react";
import { Textarea as TextareaPrimitive } from "@ui-sdk/react/textarea";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@publikit/utils";
import { controlStateClassName } from "../../internal/form-control-class-names";

/**
 * `ghost` drops the border, background and focus ring for a field inside a shell that draws
 * them (a composer box). It hides the scrollbar and fades the scrolled edges, so with
 * `autoResize` and a `max-h-*` it never shows an OS scrollbar.
 */
const textareaVariants = cva("flex w-full text-sm placeholder:text-muted-foreground focus-visible:outline-none", {
  variants: {
    variant: {
      default:
        "min-h-[80px] rounded-md border border-input bg-background px-3 py-2 ring-offset-background focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
      ghost: "no-scrollbar scroll-fade-y resize-none border-0 bg-transparent p-0 shadow-none",
    },
  },
  defaultVariants: {
    variant: "default",
  },
});

export type TextareaProps = React.ComponentProps<typeof TextareaPrimitive> & VariantProps<typeof textareaVariants>;

function Textarea({ className, variant, ...props }: TextareaProps) {
  return (
    <TextareaPrimitive
      className={cn(textareaVariants({ variant }), controlStateClassName, className)}
      {...props}
    />
  );
}

export { Textarea };
