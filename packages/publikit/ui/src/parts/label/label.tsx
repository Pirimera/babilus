import * as React from "react";
import { Label as LabelPrimitive } from "@ui-sdk/react/label";

import { cn } from "@publikit/utils";

export type LabelProps = React.ComponentProps<typeof LabelPrimitive>;

/** Dims beside a disabled `peer` control (the UI SDK sets `data-disabled` on it), like `FieldLabel`. */
function Label({ className, ...props }: LabelProps) {
  return (
    <LabelPrimitive
      className={cn(
        "text-sm font-medium leading-snug select-none peer-data-[disabled]:cursor-not-allowed peer-data-[disabled]:opacity-70",
        className,
      )}
      {...props}
    />
  );
}

export { Label };
