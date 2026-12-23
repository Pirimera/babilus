import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@publikit/utils";

const alertVariants = cva(
  "relative w-full rounded-lg border p-4 [&>svg~*]:ps-7 [&>svg+div]:translate-y-[-3px] [&>svg]:absolute [&>svg]:start-4 [&>svg]:top-4 [&>svg]:text-foreground",
  {
    variants: {
      variant: {
        default: "bg-background text-foreground",
        destructive: "border-destructive/50 text-destructive dark:border-destructive [&>svg]:text-destructive",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
);

/**
 * A static callout. It is not a live region: pass `role="alert"` (urgent) or
 * `role="status"` only when the alert appears in response to something.
 */
export type AlertProps = React.ComponentProps<"div"> & VariantProps<typeof alertVariants>;
export type AlertTitleProps = React.ComponentProps<"h5">;
export type AlertDescriptionProps = React.ComponentProps<"div">;

function Alert({ className, variant, ...props }: AlertProps) {
  return <div data-slot="alert" className={cn(alertVariants({ variant }), className)} {...props} />;
}

function AlertTitle({ className, ...props }: AlertTitleProps) {
  return (
    <h5 data-slot="alert-title" className={cn("mb-1 font-medium leading-tight tracking-tight", className)} {...props} />
  );
}

function AlertDescription({ className, ...props }: AlertDescriptionProps) {
  return <div data-slot="alert-description" className={cn("text-sm [&_p]:leading-relaxed", className)} {...props} />;
}

export { Alert, AlertTitle, AlertDescription };
