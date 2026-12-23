import * as React from "react";
import {
  Collapsible as CollapsiblePrimitive,
  CollapsiblePanel as CollapsiblePanelPrimitive,
  CollapsibleTrigger as CollapsibleTriggerPrimitive,
} from "@ui-sdk/react/collapsible";

import { cn } from "@publikit/utils";

export type CollapsibleProps = React.ComponentProps<typeof CollapsiblePrimitive>;
export type CollapsibleTriggerProps = React.ComponentProps<typeof CollapsibleTriggerPrimitive>;
export type CollapsibleContentProps = React.ComponentProps<typeof CollapsiblePanelPrimitive>;

const Collapsible = CollapsiblePrimitive;

function CollapsibleTrigger(props: CollapsibleTriggerProps) {
  return <CollapsibleTriggerPrimitive {...props} />;
}

/** Opens and closes by animating its height (off with reduced motion), like `AccordionContent`. */
function CollapsibleContent({ className, ...props }: CollapsibleContentProps) {
  return (
    <CollapsiblePanelPrimitive
      className={cn(
        "h-(--collapsible-panel-height) overflow-hidden transition-[height] duration-200 ease-out data-[starting-style]:h-0 data-[ending-style]:h-0 motion-reduce:transition-none",
        className,
      )}
      {...props}
    />
  );
}

export { Collapsible, CollapsibleTrigger, CollapsibleContent };
