import * as React from "react";
import {
  Menu,
  MenuCheckboxItem,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuItemIndicator,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuSub,
  MenuSubContent,
  MenuSubTrigger,
  MenuTrigger,
} from "@ui-sdk/react/menu";
import { Check, ChevronRight, Circle } from "lucide-react";

import { cn } from "@publikit/utils";
import type { WithNodeChildren } from "../../internal/node-children";
import {
  menuContentClassName,
  menuIndicatorClassName,
  menuIndicatorItemClassName,
  menuInsetClassName,
  menuItemClassName,
  menuLabelClassName,
  menuSeparatorClassName,
  menuShortcutClassName,
} from "../../internal/menu-class-names";

export type DropdownMenuProps = React.ComponentProps<typeof Menu>;
export type DropdownMenuTriggerProps = React.ComponentProps<typeof MenuTrigger>;
export type DropdownMenuContentProps = React.ComponentProps<typeof MenuContent>;
export type DropdownMenuItemProps = React.ComponentProps<typeof MenuItem> & { inset?: boolean };
export type DropdownMenuCheckboxItemProps = WithNodeChildren<React.ComponentProps<typeof MenuCheckboxItem>>;
export type DropdownMenuShortcutProps = React.ComponentProps<"span">;
export type DropdownMenuRadioGroupProps = React.ComponentProps<typeof MenuRadioGroup>;
export type DropdownMenuRadioItemProps = WithNodeChildren<React.ComponentProps<typeof MenuRadioItem>>;
export type DropdownMenuGroupProps = React.ComponentProps<typeof MenuGroup>;
export type DropdownMenuLabelProps = React.ComponentProps<typeof MenuGroupLabel> & { inset?: boolean };
export type DropdownMenuSeparatorProps = React.ComponentProps<typeof MenuSeparator>;
export type DropdownMenuSubProps = React.ComponentProps<typeof MenuSub>;
export type DropdownMenuSubTriggerProps = WithNodeChildren<React.ComponentProps<typeof MenuSubTrigger>> & { inset?: boolean };
export type DropdownMenuSubContentProps = React.ComponentProps<typeof MenuSubContent>;

const DropdownMenu = Menu;

const DropdownMenuGroup = MenuGroup;

const DropdownMenuRadioGroup = MenuRadioGroup;

const DropdownMenuSub = MenuSub;

function DropdownMenuTrigger(props: DropdownMenuTriggerProps) {
  return <MenuTrigger {...props} />;
}

function DropdownMenuContent({ className, sideOffset = 4, ...props }: DropdownMenuContentProps) {
  return <MenuContent sideOffset={sideOffset} className={cn(menuContentClassName, className)} {...props} />;
}

function DropdownMenuSubContent({ className, ...props }: DropdownMenuSubContentProps) {
  return <MenuSubContent className={cn(menuContentClassName, "shadow-lg", className)} {...props} />;
}

function DropdownMenuSubTrigger({ className, inset, children, ...props }: DropdownMenuSubTriggerProps) {
  return (
    <MenuSubTrigger
      className={cn(menuItemClassName, "data-[open]:bg-accent data-[open]:text-accent-foreground", inset && menuInsetClassName, className)}
      {...props}
    >
      {children}
      <ChevronRight className="ms-auto rtl:rotate-180" aria-hidden="true" />
    </MenuSubTrigger>
  );
}

function DropdownMenuItem({ className, inset, ...props }: DropdownMenuItemProps) {
  return <MenuItem className={cn(menuItemClassName, inset && menuInsetClassName, className)} {...props} />;
}

function DropdownMenuCheckboxItem({ className, children, ...props }: DropdownMenuCheckboxItemProps) {
  return (
    <MenuCheckboxItem className={cn(menuIndicatorItemClassName, className)} {...props}>
      <span className={menuIndicatorClassName}>
        <MenuItemIndicator>
          <Check aria-hidden="true" />
        </MenuItemIndicator>
      </span>
      {children}
    </MenuCheckboxItem>
  );
}

function DropdownMenuRadioItem({ className, children, ...props }: DropdownMenuRadioItemProps) {
  return (
    <MenuRadioItem className={cn(menuIndicatorItemClassName, className)} {...props}>
      <span className={menuIndicatorClassName}>
        <MenuItemIndicator>
          <Circle className="size-2 fill-current" aria-hidden="true" />
        </MenuItemIndicator>
      </span>
      {children}
    </MenuRadioItem>
  );
}

function DropdownMenuLabel({ className, inset, ...props }: DropdownMenuLabelProps) {
  return <MenuGroupLabel className={cn(menuLabelClassName, inset && menuInsetClassName, className)} {...props} />;
}

function DropdownMenuSeparator({ className, ...props }: DropdownMenuSeparatorProps) {
  return <MenuSeparator className={cn(menuSeparatorClassName, className)} {...props} />;
}

function DropdownMenuShortcut({ className, ...props }: DropdownMenuShortcutProps) {
  return <span data-slot="menu-shortcut" className={cn(menuShortcutClassName, className)} {...props} />;
}

export {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
};
