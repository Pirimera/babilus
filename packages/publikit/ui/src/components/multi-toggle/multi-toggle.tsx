import type { ComponentType, CSSProperties } from 'react';
import { Toggle, ToggleGroup } from '@ui-sdk/react/toggle';
import { cn } from '@publikit/utils';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type MultiToggleVariant = 'pill' | 'plain';
export type MultiToggleSelectionMode = 'single' | 'multiple';

export interface MultiToggleColorConfig {
  /** Fill of the pressed option. */
  background?: string;
  /** Text on `background` while pressed (default white). Without `background`, the text colour in every state. */
  text?: string;
  border?: string;
  hoverBackground?: string;
}

export interface MultiToggleOption {
  value: string;
  label: string;
  icon?: ComponentType<{ className?: string }> | string;
  color?: MultiToggleColorConfig;
  badge?: number;
  disabled?: boolean;
}

export interface MultiToggleClassNames {
  root?: string;
  item?: string;
  itemActive?: string;
  itemInactive?: string;
  icon?: string;
  iconActive?: string;
  iconInactive?: string;
  label?: string;
  badge?: string;
  badgeActive?: string;
  badgeInactive?: string;
}

export interface MultiToggleProps {
  options: MultiToggleOption[];
  value?: string | string[];
  onValueChange: (value: string | string[]) => void;
  variant?: MultiToggleVariant;
  /** Default: `multiple`. With `single`, `value` and `onValueChange` carry one string. */
  selectionMode?: MultiToggleSelectionMode;
  /** In single mode, whether pressing the active option clears it. Default: true */
  allowDeselect?: boolean;
  /** In single mode, the value reported when the active option is cleared. Default: empty string */
  emptyValue?: string;
  /** Names the group. */
  'aria-label'?: string;
  className?: string;
  classNames?: MultiToggleClassNames;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function normalizeValue(value: string | string[] | undefined): string[] {
  return Array.isArray(value) ? value : value ? [value] : [];
}

/** Option colors travel as CSS variables so hover and pressed states stay in CSS. */
function getColorStyles(option: MultiToggleOption): CSSProperties | undefined {
  const color = option.color;
  if (!color) return undefined;
  return {
    '--multi-toggle-bg': color.background,
    '--multi-toggle-text': color.text,
    '--multi-toggle-border': color.border ?? color.background,
    '--multi-toggle-hover': color.hoverBackground,
  } as CSSProperties;
}

function getColorClassNames(option: MultiToggleOption): string | undefined {
  const color = option.color;
  if (!color) return undefined;
  return cn(
    'bg-transparent',
    // With a fill, `text` is the on-fill colour: unpressed options keep the theme text colour.
    color.text && !color.background && 'text-(--multi-toggle-text)',
    (color.border ?? color.background) && 'border-(--multi-toggle-border)',
    // Custom fill colour from the consumer: default to white text on it (theme-independent).
    color.background && 'data-[pressed]:bg-(--multi-toggle-bg) data-[pressed]:text-(--multi-toggle-text,#ffffff)',
    color.hoverBackground && 'hover:bg-(--multi-toggle-hover) data-[pressed]:hover:bg-(--multi-toggle-hover)',
  );
}

function getVariantClassNames(variant: MultiToggleVariant): string {
  if (variant === 'plain') {
    return 'inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';
  }

  return cn(
    'inline-flex items-center gap-1.5 px-3 py-1.5',
    'rounded-full border border-solid',
    'text-xs font-medium',
    'cursor-pointer transition-all duration-200',
    'relative',
    'focus-visible:outline-none focus-visible:ring-0 focus-visible:ring-offset-0 focus-visible:border-primary',
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/** Pill or plain toggle group: one tab stop, arrow keys between options. */
export function MultiToggle({
  options,
  value,
  onValueChange,
  variant = 'pill',
  selectionMode = 'multiple',
  allowDeselect = true,
  emptyValue = '',
  'aria-label': ariaLabel,
  className,
  classNames,
}: MultiToggleProps) {
  const valueArray = normalizeValue(value);
  const multiple = selectionMode === 'multiple';

  return (
    <ToggleGroup
      value={valueArray}
      onValueChange={(next) => {
        if (multiple) {
          onValueChange(next);
          return;
        }
        onValueChange(next[0] ?? emptyValue);
      }}
      multiple={multiple}
      deselectable={allowDeselect}
      aria-label={ariaLabel}
      className={cn('flex items-center gap-1.5 flex-nowrap', classNames?.root, className)}
      data-slot="multi-toggle"
      data-variant={variant}
      data-selection-mode={selectionMode}
    >
      {options.map((option) => {
        const isActive = valueArray.includes(option.value);
        const Icon = typeof option.icon === 'string' ? null : option.icon;
        const iconClassName = cn(
          isActive ? 'opacity-100' : 'opacity-70',
          classNames?.icon,
          isActive ? classNames?.iconActive : classNames?.iconInactive,
        );

        return (
          <Toggle
            key={option.value}
            value={option.value}
            disabled={option.disabled}
            className={cn(
              getVariantClassNames(variant),
              'data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50',
              option.color
                ? getColorClassNames(option)
                : 'bg-transparent text-foreground border-border hover:bg-accent/50 data-[pressed]:bg-primary data-[pressed]:text-primary-foreground data-[pressed]:border-primary data-[pressed]:hover:bg-primary data-[pressed]:hover:opacity-90',
              classNames?.item,
              isActive ? classNames?.itemActive : classNames?.itemInactive,
            )}
            style={getColorStyles(option)}
            data-slot="multi-toggle-item"
          >
            {typeof option.icon === 'string' && (
              <span className={cn('shrink-0 text-sm', iconClassName)}>{option.icon}</span>
            )}
            {Icon && <Icon className={cn('shrink-0 w-3.5 h-3.5', iconClassName)} />}

            <span className={cn('text-xs leading-tight whitespace-nowrap', classNames?.label)}>
              {option.label}
            </span>

            {option.badge !== undefined && option.badge > 0 && (
              <span
                className={cn(
                  'inline-flex items-center justify-center',
                  'min-w-[18px] h-[18px] px-1.5 rounded-full',
                  'text-[10px] font-semibold leading-none',
                  'transition-colors duration-200',
                  isActive ? 'bg-current/20 text-current' : 'bg-muted/80 text-muted-foreground',
                  classNames?.badge,
                  isActive ? classNames?.badgeActive : classNames?.badgeInactive,
                )}
                data-slot="multi-toggle-badge"
              >
                {option.badge}
              </span>
            )}
          </Toggle>
        );
      })}
    </ToggleGroup>
  );
}
