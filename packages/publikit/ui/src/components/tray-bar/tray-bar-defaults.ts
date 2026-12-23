import { cn } from '@publikit/utils';
import type { TrayBarClassNames } from './tray-bar';

export type ResolveTrayBarClassNamesOptions = {
  clearBottomNavigation?: boolean;
};

// ---------------------------------------------------------------------------
// Default class names
// ---------------------------------------------------------------------------

const hideScrollbar = 'no-scrollbar';
const dockIconSm = 'h-3 w-3';
const dockIconMd = 'h-4 w-4';
const dockActionButton =
  'rounded-full !p-0 text-secondary-foreground/80 hover:bg-foreground/20';
const dockDestructiveButton =
  'rounded-full !p-0 text-secondary-foreground/80 hover:bg-foreground/15 hover:text-destructive';

const rootTopPositionClassNames = [
  'data-[position=top-start]:start-4 data-[position=top-start]:top-4',
  'data-[position=top-end]:end-4 data-[position=top-end]:top-4',
  'data-[position=top-center]:left-1/2 data-[position=top-center]:top-4 data-[position=top-center]:-translate-x-1/2',
].join(' ');

const rootBottomPositionCompactClassNames = [
  'data-[position=bottom-start]:bottom-4 data-[position=bottom-start]:start-4',
  'data-[position=bottom-end]:bottom-4 data-[position=bottom-end]:end-4',
  'data-[position=bottom-center]:bottom-4 data-[position=bottom-center]:left-1/2 data-[position=bottom-center]:-translate-x-1/2',
].join(' ');

// `--bottom-navigation-inset` comes from `@publikit/bottomnavigation/styles.css`
// (bar height + safe area); without it the tray clears a plain 4rem bar.
const rootBottomPositionWithNavClearanceClassNames = [
  'data-[position=bottom-start]:bottom-[calc(var(--bottom-navigation-inset,4rem)+1rem)] md:data-[position=bottom-start]:bottom-4 data-[position=bottom-start]:start-4',
  'data-[position=bottom-end]:bottom-[calc(var(--bottom-navigation-inset,4rem)+1rem)] md:data-[position=bottom-end]:bottom-4 data-[position=bottom-end]:end-4',
  'data-[position=bottom-center]:bottom-[calc(var(--bottom-navigation-inset,4rem)+1rem)] md:data-[position=bottom-center]:bottom-4 data-[position=bottom-center]:left-1/2 data-[position=bottom-center]:-translate-x-1/2',
].join(' ');

export function getTrayBarRootClassNames(clearBottomNavigation = true): string {
  const bottomPositionClassNames = clearBottomNavigation
    ? rootBottomPositionWithNavClearanceClassNames
    : rootBottomPositionCompactClassNames;

  return ['pointer-events-none fixed z-[1000]', bottomPositionClassNames, rootTopPositionClassNames].join(
    ' ',
  );
}

export const DEFAULT_TRAY_BAR_SLOT_CLASS_NAMES = {
  panel:
    'pointer-events-auto flex items-center gap-2 rounded-full border border-border bg-secondary/60 p-1 shadow-xl backdrop-blur-xl',
  panelOpen: '',
  panelClosed: '',
  itemList: `flex max-w-[80vw] items-center gap-1 overflow-x-auto scroll-fade-x p-1 overflow-y-visible whitespace-nowrap ${hideScrollbar}`,
  item: 'group relative flex items-center gap-2 rounded-full bg-muted/40 shadow-sm backdrop-blur px-2 py-1 text-sm text-foreground',
  itemTitle: 'max-w-28 truncate text-xs',
  itemBusyIndicator: 'h-2 w-2 shrink-0 rounded-full bg-primary',
  itemRestoreButton: `${dockActionButton} hover:text-secondary-foreground`,
  itemRestoreIcon: dockIconSm,
  itemRemoveButton: `${dockActionButton} !h-4 !w-4 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100 hover:bg-destructive/10 hover:text-destructive`,
  itemRemoveIcon: dockIconSm,
  clearButton: dockDestructiveButton,
  clearIcon: dockIconMd,
  toggleWrapper: 'relative flex items-center',
  toggleButton: `${dockActionButton} !h-9 !w-9 bg-foreground/10 hover:bg-foreground/15`,
  // Chevrons point along the inline axis: mirror them in RTL.
  toggleIcon: `${dockIconMd} rtl:-scale-x-100`,
  countBadge: 'absolute -end-1 -top-1 bg-foreground/60 text-secondary-foreground',
} satisfies Omit<TrayBarClassNames, 'root'>;

export const DEFAULT_TRAY_BAR_CLASS_NAMES: TrayBarClassNames = {
  root: getTrayBarRootClassNames(true),
  ...DEFAULT_TRAY_BAR_SLOT_CLASS_NAMES,
};

const TRAY_BAR_SLOT_CLASS_NAME_KEYS = Object.keys(
  DEFAULT_TRAY_BAR_SLOT_CLASS_NAMES,
) as Array<keyof Omit<TrayBarClassNames, 'root'>>;

export function resolveTrayBarClassNames(
  classNames?: TrayBarClassNames,
  options?: ResolveTrayBarClassNamesOptions,
): TrayBarClassNames {
  const clearBottomNavigation = options?.clearBottomNavigation !== false;
  const merged: TrayBarClassNames = {
    root: cn(getTrayBarRootClassNames(clearBottomNavigation), classNames?.root),
  };

  for (const key of TRAY_BAR_SLOT_CLASS_NAME_KEYS) {
    merged[key] = cn(DEFAULT_TRAY_BAR_SLOT_CLASS_NAMES[key], classNames?.[key]);
  }

  return merged;
}
