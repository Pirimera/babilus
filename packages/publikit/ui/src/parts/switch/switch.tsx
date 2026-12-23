import * as React from "react";
import { Switch as SwitchPrimitive, SwitchThumb } from "@ui-sdk/react/switch";

import { cn } from "@publikit/utils";
import { choiceStateClassName } from "../../internal/form-control-class-names";

export type SwitchProps = React.ComponentProps<typeof SwitchPrimitive>;

function Switch({ className, ...props }: SwitchProps) {
  return (
    <SwitchPrimitive
      className={cn(
        "peer inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border-2 border-transparent transition-colors data-[checked]:bg-primary data-[unchecked]:bg-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
        choiceStateClassName,
        className,
      )}
      {...props}
    >
      <SwitchThumb className="pointer-events-none block h-5 w-5 rounded-full bg-background shadow-lg ring-0 transition-transform data-[checked]:translate-x-5 data-[unchecked]:translate-x-0 rtl:data-[checked]:-translate-x-5" />
    </SwitchPrimitive>
  );
}

export { Switch };
