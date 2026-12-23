"use client";

import * as React from "react";
import {
  TriggerMenu,
  TriggerMenuContent as TriggerMenuContentPrimitive,
  TriggerMenuEmpty as TriggerMenuEmptyPrimitive,
  TriggerMenuGroup as TriggerMenuGroupPrimitive,
  TriggerMenuGroupLabel as TriggerMenuGroupLabelPrimitive,
  TriggerMenuItem as TriggerMenuItemPrimitive,
  TriggerMenuItemIcon as TriggerMenuItemIconPrimitive,
  TriggerMenuList as TriggerMenuListPrimitive,
  TriggerMenuSeparator as TriggerMenuSeparatorPrimitive,
  TriggerMenuStatus as TriggerMenuStatusPrimitive,
} from "@ui-sdk/react/trigger-menu";

import { cn } from "@publikit/utils";
import {
  menuContentClassName,
  menuItemClassName,
  menuLabelClassName,
  menuSeparatorClassName,
} from "../../internal/menu-class-names";

export type {
  EditorChange,
  EditorReplaceOptions,
  TextEditorAdapter,
  TextRange,
  TextRect,
  TokenInsert,
  TriggerDefinition,
  TriggerMatch,
  TriggerMenuController,
  TriggerMenuOpenChangeReason,
  TriggerMenuProps,
  TriggerMenuSelectDetails,
} from "@ui-sdk/react/trigger-menu";

export type TriggerMenuContentProps = React.ComponentProps<typeof TriggerMenuContentPrimitive>;

/** The suggestions popup, anchored at the caret; it scrolls within the space below the line. */
function TriggerMenuContent({ className, ...props }: TriggerMenuContentProps) {
  return <TriggerMenuContentPrimitive className={cn(menuContentClassName, "w-72", className)} {...props} />;
}

export type TriggerMenuListProps = React.ComponentProps<typeof TriggerMenuListPrimitive>;

function TriggerMenuList({ className, ...props }: TriggerMenuListProps) {
  return <TriggerMenuListPrimitive className={cn("flex flex-col gap-px outline-none", className)} {...props} />;
}

export type TriggerMenuItemProps<T = string> = Parameters<typeof TriggerMenuItemPrimitive<T>>[0];

function TriggerMenuItem<T = string>({ className, ...props }: TriggerMenuItemProps<T>) {
  return <TriggerMenuItemPrimitive<T> className={cn(menuItemClassName, className)} {...props} />;
}

export type TriggerMenuItemIconProps = React.ComponentProps<typeof TriggerMenuItemIconPrimitive>;

/** An icon inside a suggestion, skipped by screen readers and filtering. `mirror` flips it in RTL. */
function TriggerMenuItemIcon({ className, ...props }: TriggerMenuItemIconProps) {
  return (
    <TriggerMenuItemIconPrimitive
      className={cn("flex shrink-0 items-center text-muted-foreground rtl:data-[mirror]:-scale-x-100", className)}
      {...props}
    />
  );
}

export type TriggerMenuGroupProps = React.ComponentProps<typeof TriggerMenuGroupPrimitive>;

function TriggerMenuGroup({ className, ...props }: TriggerMenuGroupProps) {
  return <TriggerMenuGroupPrimitive className={cn("flex flex-col gap-px", className)} {...props} />;
}

export type TriggerMenuGroupLabelProps = React.ComponentProps<typeof TriggerMenuGroupLabelPrimitive>;

function TriggerMenuGroupLabel({ className, ...props }: TriggerMenuGroupLabelProps) {
  return <TriggerMenuGroupLabelPrimitive className={cn(menuLabelClassName, className)} {...props} />;
}

export type TriggerMenuSeparatorProps = React.ComponentProps<typeof TriggerMenuSeparatorPrimitive>;

function TriggerMenuSeparator({ className, ...props }: TriggerMenuSeparatorProps) {
  return <TriggerMenuSeparatorPrimitive className={cn(menuSeparatorClassName, className)} {...props} />;
}

export type TriggerMenuEmptyProps = React.ComponentProps<typeof TriggerMenuEmptyPrimitive>;

function TriggerMenuEmpty({ className, ...props }: TriggerMenuEmptyProps) {
  return (
    <TriggerMenuEmptyPrimitive
      className={cn("px-2 py-6 text-center text-sm text-muted-foreground", className)}
      {...props}
    />
  );
}

export type TriggerMenuStatusProps = React.ComponentProps<typeof TriggerMenuStatusPrimitive>;

/** The polite count announcement; visually hidden by default, as screen readers are its only audience. */
function TriggerMenuStatus({ className, ...props }: TriggerMenuStatusProps) {
  return <TriggerMenuStatusPrimitive className={cn("sr-only", className)} {...props} />;
}

export {
  TriggerMenu,
  TriggerMenuContent,
  TriggerMenuEmpty,
  TriggerMenuGroup,
  TriggerMenuGroupLabel,
  TriggerMenuItem,
  TriggerMenuItemIcon,
  TriggerMenuList,
  TriggerMenuSeparator,
  TriggerMenuStatus,
};
