import { cn } from "@publikit/utils";

/**
 * One look for every menu: dropdown, context menu and menubar build their parts
 * from these, so items, indicators, labels, separators and shortcuts match.
 */

/** Popup box shared by menu content and submenu content. */
export const menuContentClassName = cn(
  "m-0 max-h-(--available-height) min-w-[8rem] origin-[var(--transform-origin)] scroll-fade overflow-x-hidden overflow-y-auto rounded-md border bg-popover p-1 text-popover-foreground shadow-md outline-none transition-[opacity,scale] duration-150 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 data-[ending-style]:scale-95 data-[ending-style]:opacity-0 motion-reduce:transition-none",
  'no-scrollbar',
);

const menuRowClassName =
  "group/menu-item relative flex cursor-default select-none items-center gap-2 rounded-sm py-1.5 text-sm outline-none transition-colors data-[disabled]:pointer-events-none data-[disabled]:opacity-50 data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4";

/**
 * Plain item and submenu trigger. `destructive` items (SDK `data-destructive`) turn red; the hint
 * an item's `shortcut` prop renders matches `DropdownMenuShortcut`.
 */
export const menuItemClassName = cn(
  menuRowClassName,
  "px-2 data-[destructive]:text-destructive data-[destructive]:data-[highlighted]:bg-destructive/10 data-[destructive]:data-[highlighted]:text-destructive",
  "*:data-[slot=menu-shortcut]:ms-auto *:data-[slot=menu-shortcut]:text-xs *:data-[slot=menu-shortcut]:tracking-widest *:data-[slot=menu-shortcut]:text-muted-foreground *:data-[slot=menu-shortcut]:[direction:ltr] *:data-[slot=menu-shortcut]:[unicode-bidi:isolate]",
);

/** Checkbox and radio items: the indicator sits in the inline-start gutter. */
export const menuIndicatorItemClassName = cn(menuRowClassName, "ps-8 pe-2");

/** The inline-start gutter the indicator is drawn in. */
export const menuIndicatorClassName = "pointer-events-none absolute start-2 flex size-4 items-center justify-center";

/** Lines a plain item, label or submenu trigger up with indicator items. */
export const menuInsetClassName = "ps-8";

export const menuLabelClassName = "px-2 py-1.5 text-xs font-medium text-muted-foreground";

export const menuSeparatorClassName = "-mx-1 my-1 h-px bg-border";

export const menuShortcutClassName =
  // Key combos read left to right in every locale, so the span is an isolated LTR run.
  "ms-auto text-xs tracking-widest text-muted-foreground [direction:ltr] [unicode-bidi:isolate] group-data-[highlighted]/menu-item:text-accent-foreground";
