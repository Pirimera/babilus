import * as React from "react";
import {
  Command as CommandPrimitive,
  CommandEmpty as CommandEmptyPrimitive,
  CommandGroup as CommandGroupPrimitive,
  CommandGroupLabel as CommandGroupLabelPrimitive,
  CommandInput as CommandInputPrimitive,
  CommandItem as CommandItemPrimitive,
  CommandItemIcon as CommandItemIconPrimitive,
  CommandList as CommandListPrimitive,
  CommandSeparator as CommandSeparatorPrimitive,
  CommandShortcut as CommandShortcutPrimitive,
  CommandStatus as CommandStatusPrimitive,
} from "@ui-sdk/react/command";
import { Search } from "lucide-react";

import { cn } from "@publikit/utils";

export type CommandProps = React.ComponentProps<typeof CommandPrimitive>;
export type CommandInputProps = React.ComponentProps<typeof CommandInputPrimitive>;
export type CommandListProps = React.ComponentProps<typeof CommandListPrimitive>;
export type CommandEmptyProps = React.ComponentProps<typeof CommandEmptyPrimitive>;
export type CommandStatusProps = React.ComponentProps<typeof CommandStatusPrimitive>;
export type CommandGroupProps = React.ComponentProps<typeof CommandGroupPrimitive>;
export type CommandGroupLabelProps = React.ComponentProps<typeof CommandGroupLabelPrimitive>;
export type CommandItemProps = React.ComponentProps<typeof CommandItemPrimitive>;
export type CommandItemIconProps = React.ComponentProps<typeof CommandItemIconPrimitive>;
export type CommandSeparatorProps = React.ComponentProps<typeof CommandSeparatorPrimitive>;
export type CommandShortcutProps = React.ComponentProps<typeof CommandShortcutPrimitive>;

function Command({ className, ...props }: CommandProps) {
  return (
    <CommandPrimitive
      className={cn(
        "flex size-full flex-col overflow-hidden rounded-xl bg-popover p-1 text-popover-foreground",
        className,
      )}
      {...props}
    />
  );
}

function CommandInput({ className, ...props }: CommandInputProps) {
  return (
    <div className="flex h-8 items-center gap-2 rounded-lg border border-input bg-input/20 px-2.5 transition-colors has-focus-visible:border-ring has-focus-visible:ring-3 has-focus-visible:ring-ring/50">
      <Search className="size-4 shrink-0 opacity-50" aria-hidden="true" />
      <CommandInputPrimitive
        className={cn(
          "w-full bg-transparent text-sm outline-hidden placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-50",
          className,
        )}
        {...props}
      />
    </div>
  );
}

function CommandList({ className, ...props }: CommandListProps) {
  return (
    <CommandListPrimitive
      className={cn("max-h-72 scroll-fade scroll-py-1 overflow-x-hidden overflow-y-auto outline-none", className)}
      {...props}
    />
  );
}

function CommandEmpty({ className, ...props }: CommandEmptyProps) {
  // Empty and Status stay mounted as live regions with no text while there are
  // matches; `empty:` drops their padding then instead of hiding them.
  return <CommandEmptyPrimitive className={cn("py-6 text-center text-sm empty:py-0", className)} {...props} />;
}

function CommandStatus({ className, ...props }: CommandStatusProps) {
  return (
    <CommandStatusPrimitive
      className={cn("flex items-center justify-center py-6 text-sm text-muted-foreground empty:py-0", className)}
      {...props}
    />
  );
}

function CommandGroup({ className, ...props }: CommandGroupProps) {
  return <CommandGroupPrimitive className={cn("overflow-hidden p-1 text-foreground", className)} {...props} />;
}

function CommandGroupLabel({ className, ...props }: CommandGroupLabelProps) {
  return (
    <CommandGroupLabelPrimitive
      className={cn("px-2 py-1.5 text-xs font-medium text-muted-foreground", className)}
      {...props}
    />
  );
}

function CommandSeparator({ className, ...props }: CommandSeparatorProps) {
  return <CommandSeparatorPrimitive className={cn("-mx-1 h-px bg-border", className)} {...props} />;
}

function CommandItem({ className, ...props }: CommandItemProps) {
  return (
    <CommandItemPrimitive
      className={cn(
        "group/command-item relative flex cursor-default items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-hidden select-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50 data-[highlighted]:bg-muted data-[highlighted]:text-foreground [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
        className,
      )}
      {...props}
    />
  );
}

function CommandItemIcon({ className, ...props }: CommandItemIconProps) {
  return <CommandItemIconPrimitive className={cn("flex shrink-0 items-center", className)} {...props} />;
}

function CommandShortcut({ className, ...props }: CommandShortcutProps) {
  return (
    <CommandShortcutPrimitive
      className={cn(
        "ms-auto text-xs tracking-widest text-muted-foreground group-data-[highlighted]/command-item:text-foreground",
        className,
      )}
      {...props}
    />
  );
}

export {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandGroupLabel,
  CommandInput,
  CommandItem,
  CommandItemIcon,
  CommandList,
  CommandSeparator,
  CommandShortcut,
  CommandStatus,
};
