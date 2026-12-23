import * as React from "react";
import { Separator as SeparatorPrimitive } from "@ui-sdk/react/separator";

import { cn } from "@publikit/utils";

export type SeparatorProps = React.ComponentProps<typeof SeparatorPrimitive>;

function Separator({ className, orientation = "horizontal", ...props }: SeparatorProps) {
  return (
    <SeparatorPrimitive
      orientation={orientation}
      className={cn("shrink-0 bg-border", orientation === "horizontal" ? "h-[1px] w-full" : "h-full w-[1px]", className)}
      {...props}
    />
  );
}

export { Separator };
