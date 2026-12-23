import * as React from "react";
import { Tabs as TabsPrimitive, TabsList as TabsListPrimitive, TabsPanel, TabsTab } from "@ui-sdk/react/tabs";

import { cn } from "@publikit/utils";

type TabsPrimitiveProps<T extends string> = React.ComponentProps<typeof TabsPrimitive<T>>;
type TabsValueChangeDetails<T extends string> = Parameters<NonNullable<TabsPrimitiveProps<T>["onValueChange"]>>[1];

export type TabsProps<T extends string = string> = Omit<TabsPrimitiveProps<T>, "onValueChange"> & {
  /** Runs when a tab is selected. Clearing the selection (`null`) is not reported. */
  onValueChange?: (value: T, details: TabsValueChangeDetails<T>) => void;
};
export type TabsListProps = React.ComponentProps<typeof TabsListPrimitive>;
export type TabsTriggerProps = React.ComponentProps<typeof TabsTab>;
export type TabsContentProps = React.ComponentProps<typeof TabsPanel>;

/** `orientation="vertical"` puts the list beside the panels. */
function Tabs<T extends string = string>({ className, onValueChange, ...props }: TabsProps<T>) {
  return (
    <TabsPrimitive<T>
      className={cn("group/tabs data-[orientation=vertical]:flex data-[orientation=vertical]:gap-2", className)}
      {...props}
      onValueChange={
        onValueChange &&
        ((value, details) => {
          if (value !== null) onValueChange(value, details);
        })
      }
    />
  );
}

function TabsList({ className, ...props }: TabsListProps) {
  return (
    <TabsListPrimitive
      className={cn(
        // A list wider than its box scrolls sideways (no OS scrollbar); `center-safe` keeps the first tab reachable.
        "inline-flex h-10 max-w-full items-center justify-center-safe overflow-x-auto no-scrollbar rounded-md bg-muted p-1 text-muted-foreground",
        "group-data-[orientation=vertical]/tabs:h-auto group-data-[orientation=vertical]/tabs:shrink-0 group-data-[orientation=vertical]/tabs:flex-col group-data-[orientation=vertical]/tabs:items-stretch group-data-[orientation=vertical]/tabs:overflow-x-visible",
        className,
      )}
      {...props}
    />
  );
}

function TabsTrigger({ className, ...props }: TabsTriggerProps) {
  return (
    <TabsTab
      className={cn(
        "inline-flex items-center justify-center whitespace-nowrap rounded-sm px-3 py-1.5 text-sm font-medium ring-offset-background transition-all data-[selected]:bg-background data-[selected]:text-foreground data-[selected]:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 data-[disabled]:pointer-events-none data-[disabled]:opacity-50 group-data-[orientation=vertical]/tabs:justify-start",
        className,
      )}
      {...props}
    />
  );
}

function TabsContent({ className, ...props }: TabsContentProps) {
  return (
    <TabsPanel
      className={cn(
        "mt-2 min-w-0 group-data-[orientation=vertical]/tabs:mt-0 group-data-[orientation=vertical]/tabs:flex-1 ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
        className,
      )}
      {...props}
    />
  );
}

export { Tabs, TabsList, TabsTrigger, TabsContent };
