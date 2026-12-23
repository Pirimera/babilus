import { cn } from '@publikit/utils';
import type {
  MultiSelectBadgeTone,
  MultiSelectClassNames,
  MultiSelectVariant,
} from './multi-select';

// ---------------------------------------------------------------------------
// Defaults
// ---------------------------------------------------------------------------

export const DEFAULT_MULTI_SELECT_CLASS_NAMES: MultiSelectClassNames = {
  trigger:
    'flex h-8 w-full min-w-36 items-center justify-between gap-0 rounded-md border border-input bg-background px-2 text-sm shadow-xs transition-colors focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/50 has-[[data-disabled]]:pointer-events-none has-[[data-disabled]]:opacity-50',
  triggerIcon: 'me-1.5 h-3.5 w-3.5 shrink-0 text-muted-foreground',
  triggerInner: 'flex min-w-0 flex-1 items-center gap-1 overflow-hidden',
  placeholder: 'truncate text-muted-foreground',
  badge:
    'inline-flex min-w-0 max-w-32 items-center gap-1 rounded-md border-0 bg-muted px-1.5 py-0.5 text-xs text-muted-foreground',
  badgeLabel: 'truncate',
  badgeRemoveButton: 'ms-0.5 inline-flex shrink-0 rounded-full p-0.5 hover:bg-muted-foreground/20',
  badgeRemoveIcon: 'h-2.5 w-2.5',
  overflowBadge:
    'inline-flex shrink-0 items-center rounded-md border-0 bg-muted px-1.5 py-0.5 text-xs text-muted-foreground',
  triggerActions: 'ms-1 flex shrink-0 items-center gap-1 border-s border-border ps-2',
  clearButton: 'inline-flex rounded-full p-0.5 hover:bg-muted',
  clearIcon: 'h-3 w-3',
  chevron: 'h-4 w-4 shrink-0 opacity-50',
  input: 'min-w-8 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground',
  toggle: 'inline-flex shrink-0 items-center rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50',
  popover:
    'm-0 w-(--anchor-width) min-w-48 origin-[var(--transform-origin)] rounded-md border bg-popover p-0 text-popover-foreground shadow-md outline-none transition-[opacity,scale] duration-150 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 data-[ending-style]:scale-95 data-[ending-style]:opacity-0 motion-reduce:transition-none',
  // The empty message stays mounted as a live region: collapse it while it has no text.
  empty: 'px-2 py-6 text-center text-sm text-muted-foreground empty:py-0',
  /** The list's scroll viewport (inside a `ScrollArea`). */
  options: 'max-h-[240px] p-1',
  option:
    'group/multi-select-option flex w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-start text-sm transition-colors data-[highlighted]:bg-accent data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50',
  optionSelected: 'bg-accent text-accent-foreground',
  optionLabel: 'flex-1',
  optionIcon: 'h-4 w-4 shrink-0',
  optionIconEmoji: 'shrink-0 text-base',
  checkbox:
    'flex h-4 w-4 shrink-0 items-center justify-center rounded-[4px] border border-input group-data-[selected]/multi-select-option:border-primary group-data-[selected]/multi-select-option:bg-primary',
  checkboxIndicator: 'flex items-center justify-center text-primary-foreground',
};

const PILL_VARIANT_CLASS_NAMES: MultiSelectClassNames = {
  trigger:
    'h-8 w-full min-w-36 justify-between gap-0 rounded-full px-2 text-sm font-normal focus-within:ring-0 focus-within:border-primary',
  triggerInner: 'flex min-w-0 flex-1 items-center gap-1 overflow-hidden',
  triggerActions: 'ms-2 flex shrink-0 items-center gap-1 border-s-0 ps-0',
  clearButton: 'inline-flex rounded-full p-0.5 transition-colors hover:bg-accent',
  options: 'max-h-[300px] p-1',
};

const BADGE_TONE_CLASS_NAMES: Record<MultiSelectBadgeTone, MultiSelectClassNames> = {
  muted: {
    badge:
      'inline-flex min-w-0 max-w-32 items-center gap-1 border-0 bg-muted px-1.5 py-0.5 text-xs text-muted-foreground',
    overflowBadge:
      'inline-flex shrink-0 items-center border-0 bg-muted px-1.5 py-0.5 text-xs text-muted-foreground',
    badgeRemoveButton: 'ms-0.5 inline-flex shrink-0 rounded-full p-0.5 hover:bg-muted-foreground/20',
  },
  secondary: {
    badge:
      'inline-flex min-w-0 max-w-32 items-center gap-1 border-0 bg-secondary px-2 py-0 text-xs font-medium text-secondary-foreground',
    overflowBadge:
      'inline-flex shrink-0 items-center border-0 bg-secondary px-2 py-0 text-xs text-secondary-foreground',
    badgeRemoveButton:
      'ms-0.5 inline-flex shrink-0 rounded-full p-0.5 transition-colors hover:bg-secondary-foreground/20',
  },
};

export interface ResolveMultiSelectClassNamesOptions {
  variant?: MultiSelectVariant;
  badgeTone?: MultiSelectBadgeTone;
}

export function resolveBadgeTone(
  variant: MultiSelectVariant,
  badgeTone?: MultiSelectBadgeTone
): MultiSelectBadgeTone {
  return badgeTone ?? (variant === 'pill' ? 'secondary' : 'muted');
}

function getVariantOverlay(variant: MultiSelectVariant): MultiSelectClassNames {
  if (variant === 'pill') {
    return PILL_VARIANT_CLASS_NAMES;
  }
  return {};
}

function getBadgeRadiusClass(variant: MultiSelectVariant): string {
  return variant === 'pill' ? 'rounded-full' : 'rounded-md';
}

export function resolveMultiSelectClassNames(
  classNames?: MultiSelectClassNames,
  options?: ResolveMultiSelectClassNamesOptions
): MultiSelectClassNames {
  const variant = options?.variant ?? 'default';
  const badgeTone = resolveBadgeTone(variant, options?.badgeTone);
  const variantOverlay = getVariantOverlay(variant);
  const badgeToneOverlay = BADGE_TONE_CLASS_NAMES[badgeTone];
  const badgeRadius = getBadgeRadiusClass(variant);
  const merged: MultiSelectClassNames = {};

  for (const key of Object.keys(DEFAULT_MULTI_SELECT_CLASS_NAMES) as Array<
    keyof MultiSelectClassNames
  >) {
    merged[key] = cn(
      DEFAULT_MULTI_SELECT_CLASS_NAMES[key],
      variantOverlay[key],
      badgeToneOverlay[key],
      classNames?.[key]
    );
  }

  merged.badge = cn(merged.badge, badgeRadius);
  merged.overflowBadge = cn(merged.overflowBadge, badgeRadius);

  merged.badgeRemoveButton = cn(
    DEFAULT_MULTI_SELECT_CLASS_NAMES.badgeRemoveButton,
    variantOverlay.badgeRemoveButton,
    badgeToneOverlay.badgeRemoveButton,
    classNames?.badgeRemoveButton
  );
  merged.badgeRemoveIcon = cn(
    DEFAULT_MULTI_SELECT_CLASS_NAMES.badgeRemoveIcon,
    variantOverlay.badgeRemoveIcon,
    badgeToneOverlay.badgeRemoveIcon,
    classNames?.badgeRemoveIcon
  );
  return merged;
}
