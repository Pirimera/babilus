import * as React from "react";
import { Checkbox as CheckboxPrimitive, CheckboxIndicator } from "@ui-sdk/react/checkbox";
import { Check, Minus } from "lucide-react";

import { cn } from "@publikit/utils";
import { checkboxBoxClassName } from "../../internal/checkbox-class-names";
import { choiceStateClassName } from "../../internal/form-control-class-names";

export type CheckboxProps = React.ComponentProps<typeof CheckboxPrimitive> & {
  indicatorClassName?: string;
};

function Checkbox({ className, indicatorClassName, ...props }: CheckboxProps) {
  return (
    <CheckboxPrimitive
      className={cn(checkboxBoxClassName, choiceStateClassName, className)}
      {...props}
    >
      <CheckboxIndicator className={cn("flex items-center justify-center text-current", indicatorClassName)}>
        {(state) => (state.indeterminate ? <Minus className="h-4 w-4" /> : <Check className="h-4 w-4" />)}
      </CheckboxIndicator>
    </CheckboxPrimitive>
  );
}

export { Checkbox };
