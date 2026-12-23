import * as React from "react";
import { MenuContent, MenuContextTrigger } from "@ui-sdk/react/menu";

import { cn } from "@publikit/utils";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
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
  type DropdownMenuCheckboxItemProps,
  type DropdownMenuGroupProps,
  type DropdownMenuItemProps,
  type DropdownMenuLabelProps,
  type DropdownMenuProps,
  type DropdownMenuRadioGroupProps,
  type DropdownMenuRadioItemProps,
  type DropdownMenuSeparatorProps,
  type DropdownMenuShortcutProps,
  type DropdownMenuSubContentProps,
  type DropdownMenuSubProps,
  type DropdownMenuSubTriggerProps,
} from "../dropdown-menu";
import { menuContentClassName } from "../../internal/menu-class-names";

/**
 * A menu opened by right-click or long-press. Only the trigger and the popup differ
 * from `DropdownMenu`; every item part is the dropdown's, so the two menus match.
 */

export type ContextMenuProps = DropdownMenuProps;
export type ContextMenuTriggerProps = React.ComponentProps<typeof MenuContextTrigger>;
export type ContextMenuContentProps = React.ComponentProps<typeof MenuContent>;
export type ContextMenuItemProps = DropdownMenuItemProps;
export type ContextMenuCheckboxItemProps = DropdownMenuCheckboxItemProps;
export type ContextMenuRadioGroupProps = DropdownMenuRadioGroupProps;
export type ContextMenuRadioItemProps = DropdownMenuRadioItemProps;
export type ContextMenuGroupProps = DropdownMenuGroupProps;
export type ContextMenuLabelProps = DropdownMenuLabelProps;
export type ContextMenuSeparatorProps = DropdownMenuSeparatorProps;
export type ContextMenuShortcutProps = DropdownMenuShortcutProps;
export type ContextMenuSubProps = DropdownMenuSubProps;
export type ContextMenuSubTriggerProps = DropdownMenuSubTriggerProps;
export type ContextMenuSubContentProps = DropdownMenuSubContentProps;

const ContextMenu = DropdownMenu;
const ContextMenuGroup = DropdownMenuGroup;
const ContextMenuRadioGroup = DropdownMenuRadioGroup;
const ContextMenuSub = DropdownMenuSub;
const ContextMenuItem = DropdownMenuItem;
const ContextMenuCheckboxItem = DropdownMenuCheckboxItem;
const ContextMenuRadioItem = DropdownMenuRadioItem;
const ContextMenuLabel = DropdownMenuLabel;
const ContextMenuSeparator = DropdownMenuSeparator;
const ContextMenuShortcut = DropdownMenuShortcut;
const ContextMenuSubTrigger = DropdownMenuSubTrigger;
const ContextMenuSubContent = DropdownMenuSubContent;

function ContextMenuTrigger({ className, ...props }: ContextMenuTriggerProps) {
  return <MenuContextTrigger className={cn("select-none", className)} {...props} />;
}

function ContextMenuContent({ className, ...props }: ContextMenuContentProps) {
  return <MenuContent className={cn(menuContentClassName, className)} {...props} />;
}

export {
  ContextMenu,
  ContextMenuCheckboxItem,
  ContextMenuContent,
  ContextMenuGroup,
  ContextMenuItem,
  ContextMenuLabel,
  ContextMenuRadioGroup,
  ContextMenuRadioItem,
  ContextMenuSeparator,
  ContextMenuShortcut,
  ContextMenuSub,
  ContextMenuSubContent,
  ContextMenuSubTrigger,
  ContextMenuTrigger,
};
