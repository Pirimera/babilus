import * as React from "react";
import {
  Accordion as AccordionPrimitive,
  AccordionHeader,
  AccordionItem as AccordionItemPrimitive,
  AccordionPanel,
  AccordionTrigger as AccordionTriggerPrimitive,
} from "@ui-sdk/react/accordion";
import { ChevronDown } from "lucide-react";

import { cn } from "@publikit/utils";

export type AccordionProps = React.ComponentProps<typeof AccordionPrimitive>;
export type AccordionItemProps = React.ComponentProps<typeof AccordionItemPrimitive>;
export type AccordionTriggerProps = Omit<React.ComponentProps<typeof AccordionTriggerPrimitive>, "children"> & {
  children?: React.ReactNode;
};
export type AccordionContentProps = Omit<React.ComponentProps<typeof AccordionPanel>, "children"> & {
  children?: React.ReactNode;
  /** Classes for the inner box that holds the content and its padding (`className` styles the panel). */
  contentClassName?: string;
};

function Accordion({ className, ...props }: AccordionProps) {
  return <AccordionPrimitive className={cn("flex w-full flex-col", className)} {...props} />;
}

function AccordionItem({ className, ...props }: AccordionItemProps) {
  return <AccordionItemPrimitive className={cn("not-last:border-b", className)} {...props} />;
}

function AccordionTrigger({ className, children, ...props }: AccordionTriggerProps) {
  return (
    <AccordionHeader className="flex">
      <AccordionTriggerPrimitive
        className={cn(
          "group/accordion-trigger relative -mx-2 flex flex-1 items-start justify-between rounded-lg border border-transparent px-2 py-2.5 text-start text-sm font-medium transition-all outline-none hover:underline focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:after:border-ring aria-disabled:pointer-events-none aria-disabled:opacity-50 [&[data-open]>svg]:rotate-180",
          className,
        )}
        {...props}
      >
        {children}
        <ChevronDown
          aria-hidden="true"
          className="pointer-events-none ms-auto size-4 shrink-0 text-muted-foreground transition-transform duration-200"
        />
      </AccordionTriggerPrimitive>
    </AccordionHeader>
  );
}

function AccordionContent({ className, contentClassName, children, ...props }: AccordionContentProps) {
  return (
    <AccordionPanel
      className={cn(
        "h-[var(--accordion-panel-height)] overflow-hidden text-sm transition-[height] duration-200 ease-out data-[starting-style]:h-0 data-[ending-style]:h-0 motion-reduce:transition-none",
        className,
      )}
      {...props}
    >
      <div
        className={cn(
          "pt-0 pb-2.5 [&_a]:underline [&_a]:underline-offset-3 [&_a]:hover:text-foreground [&_p:not(:last-child)]:mb-4",
          contentClassName,
        )}
      >
        {children}
      </div>
    </AccordionPanel>
  );
}

export { Accordion, AccordionItem, AccordionTrigger, AccordionContent };
