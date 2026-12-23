import { memo, useMemo, useState, type ComponentType, type ReactNode } from 'react';
import {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxClear,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxList,
  ComboboxTrigger,
} from '@ui-sdk/react/combobox';
import { Check, ChevronDown, X } from 'lucide-react';
import { cn } from '@publikit/utils';
import { resolveBadgeTone, resolveMultiSelectClassNames } from './multi-select-class-names';
import { useComponentLabels } from '../../labels/ui-labels-context';
import { ScrollArea } from '../../parts/scroll-area';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type MultiSelectDisplayMode = 'badges' | 'count';

/** Visual shape/layout of the trigger and selected-value chips. */
export type MultiSelectVariant = 'default' | 'pill';

/** Color tone for selected-value badges. */
export type MultiSelectBadgeTone = 'muted' | 'secondary';

export interface MultiSelectOption {
  value: string;
  label?: string;
  disabled?: boolean;
  icon?: ComponentType<{ className?: string }> | string;
}

export interface MultiSelectLabels {
  placeholder?: string;
  /** Template for count display mode. Use `{count}` as placeholder. Default: `{count} selected` */
  selectedCount?: string;
  clear?: string;
  removeOption?: string;
  /** Shown when typing matches no option. Default: `No results` */
  empty?: string;
  /** The chevron button that opens the list. Default: `Show options` */
  toggle?: string;
}

export interface MultiSelectClassNames {
  trigger?: string;
  /** The `icon` before the selection. */
  triggerIcon?: string;
  triggerInner?: string;
  placeholder?: string;
  badge?: string;
  badgeLabel?: string;
  badgeRemoveButton?: string;
  badgeRemoveIcon?: string;
  overflowBadge?: string;
  triggerActions?: string;
  clearButton?: string;
  clearIcon?: string;
  chevron?: string;
  input?: string;
  toggle?: string;
  popover?: string;
  empty?: string;
  options?: string;
  option?: string;
  optionSelected?: string;
  optionLabel?: string;
  optionIcon?: string;
  optionIconEmoji?: string;
  checkbox?: string;
  checkboxIndicator?: string;
}

export interface MultiSelectSlots {
  badgeRemoveIcon?: ComponentType<{ className?: string }>;
  clearIcon?: ComponentType<{ className?: string }>;
  chevronIcon?: ComponentType<{ className?: string }>;
}

export interface MultiSelectProps {
  options: Array<string | MultiSelectOption>;
  value: string[];
  onValueChange: (value: string[]) => void;
  /**
   * Visual style.
   * `pill` uses a rounded-full trigger, wrapping badges, and filter-bar friendly spacing.
   * Default: `default`.
   */
  variant?: MultiSelectVariant;
  labels?: MultiSelectLabels;
  /** Number of selected values rendered as badges before showing overflow. Default: 2 */
  maxVisibleValues?: number;
  /** Trigger display when values are selected. Default: `badges` */
  displayMode?: MultiSelectDisplayMode;
  /** Show the clear-all action in dropdown trigger. Default: true */
  clearable?: boolean;
  /** Show checkboxes in dropdown option rows. Default: true */
  showCheckboxes?: boolean;
  /** Close the dropdown after selecting an option. Default: false */
  closeOnSelect?: boolean;
  /**
   * Selected-value badge color tone.
   * Defaults to `secondary` when `variant="pill"`, otherwise `muted`.
   */
  badgeTone?: MultiSelectBadgeTone;
  disabled?: boolean;
  className?: string;
  classNames?: MultiSelectClassNames;
  slots?: MultiSelectSlots;
  /** Decorative icon before the selection, e.g. the field's icon in a filter bar. */
  icon?: ComponentType<{ className?: string }>;
  /**
   * Content of an option row (after the checkbox). Defaults to the option icon and label;
   * the row is still named by the label for typeahead and screen readers.
   */
  renderOption?: (option: MultiSelectOption) => ReactNode;
  /** Names the search input; defaults to the placeholder. Prefer a visible label via `aria-labelledby`. */
  'aria-label'?: string;
  'aria-labelledby'?: string;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function normalizeOption(option: string | MultiSelectOption): MultiSelectOption {
  return typeof option === 'string' ? { value: option, label: option } : option;
}

function getOptionLabel(option: MultiSelectOption): string {
  return option.label ?? option.value;
}

function renderOptionIcon(option: MultiSelectOption, classNames: MultiSelectClassNames) {
  if (!option.icon) {
    return null;
  }

  if (typeof option.icon === 'string') {
    return <span className={classNames.optionIconEmoji}>{option.icon}</span>;
  }

  const IconComponent = option.icon;
  return <IconComponent className={classNames.optionIcon} aria-hidden />;
}

function formatSelectedCount(count: number, template?: string): string {
  const resolvedTemplate = template ?? '{count} selected';
  return resolvedTemplate.includes('{count}')
    ? resolvedTemplate.replace('{count}', String(count))
    : `${count} ${resolvedTemplate}`;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export const MultiSelect = memo(function MultiSelect({
  options,
  value,
  onValueChange,
  variant = 'default',
  labels: labelsProp,
  maxVisibleValues = 2,
  displayMode = 'badges',
  clearable = true,
  showCheckboxes = true,
  closeOnSelect = false,
  badgeTone: badgeToneProp,
  disabled = false,
  className,
  classNames,
  slots,
  icon: TriggerIcon,
  renderOption,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
}: MultiSelectProps) {
  const labels = useComponentLabels('multiSelect', labelsProp);
  const [open, setOpen] = useState(false);
  const badgeTone = resolveBadgeTone(variant, badgeToneProp);
  const resolvedClassNames = useMemo(
    () => resolveMultiSelectClassNames(classNames, { variant, badgeTone }),
    [badgeTone, classNames, variant]
  );
  const normalizedOptions = useMemo(() => options.map(normalizeOption), [options]);
  const optionByValue = useMemo(
    () => new Map(normalizedOptions.map((option) => [option.value, option])),
    [normalizedOptions],
  );
  const labelFor = (optionValue: string) => {
    const option = optionByValue.get(optionValue);
    return option ? getOptionLabel(option) : optionValue;
  };

  const BadgeRemoveIcon = slots?.badgeRemoveIcon ?? X;
  const ClearIcon = slots?.clearIcon ?? X;
  const ChevronIcon = slots?.chevronIcon ?? ChevronDown;
  const placeholder = labels.placeholder;

  const handleValueChange = (next: string[]) => {
    onValueChange(next);
    if (closeOnSelect) {
      setOpen(false);
    }
  };

  const renderSelection = () => {
    if (value.length === 0) {
      return null;
    }

    if (displayMode === 'count') {
      return (
        <span className={resolvedClassNames.placeholder}>
          {formatSelectedCount(value.length, labels.selectedCount)}
        </span>
      );
    }

    return (
      <>
        {value.slice(0, maxVisibleValues).map((selectedValue) => {
          const label = labelFor(selectedValue);
          return (
            <ComboboxChip key={selectedValue} value={selectedValue} className={resolvedClassNames.badge}>
              <span className={resolvedClassNames.badgeLabel}>{label}</span>
              <ComboboxChipRemove
                aria-label={`${labels.removeOption} ${label}`}
                className={resolvedClassNames.badgeRemoveButton}
              >
                <BadgeRemoveIcon className={resolvedClassNames.badgeRemoveIcon} aria-hidden />
              </ComboboxChipRemove>
            </ComboboxChip>
          );
        })}
        {value.length > maxVisibleValues && (
          <span className={resolvedClassNames.overflowBadge}>+{value.length - maxVisibleValues}</span>
        )}
      </>
    );
  };

  return (
    <Combobox
      multiple
      value={value}
      onValueChange={handleValueChange}
      itemToLabel={labelFor}
      open={open}
      onOpenChange={setOpen}
      disabled={disabled}
    >
      <div
        className={cn(resolvedClassNames.trigger, className)}
        data-variant={variant}
        data-badge-tone={badgeTone}
      >
        {TriggerIcon && (
          <span aria-hidden className="contents">
            <TriggerIcon className={resolvedClassNames.triggerIcon} />
          </span>
        )}
        <ComboboxChips className={resolvedClassNames.triggerInner}>
          {renderSelection()}
          <ComboboxInput
            aria-label={ariaLabel ?? (ariaLabelledBy ? undefined : placeholder)}
            aria-labelledby={ariaLabelledBy}
            placeholder={value.length === 0 ? placeholder : undefined}
            className={cn(
              resolvedClassNames.input,
              // The count is the summary: the idle input keeps a caret's width, and takes room to type once focused.
              displayMode === 'count' && value.length > 0 && 'min-w-1 focus:min-w-8',
            )}
          />
        </ComboboxChips>
        <div className={resolvedClassNames.triggerActions}>
          {clearable && value.length > 0 && (
            <ComboboxClear aria-label={labels.clear} className={resolvedClassNames.clearButton}>
              <ClearIcon className={resolvedClassNames.clearIcon} aria-hidden />
            </ComboboxClear>
          )}
          <ComboboxTrigger aria-label={labels.toggle} className={resolvedClassNames.toggle}>
            <ChevronIcon className={resolvedClassNames.chevron} aria-hidden />
          </ComboboxTrigger>
        </div>
      </div>
      <ComboboxContent align="start" sideOffset={4} className={resolvedClassNames.popover}>
        <ComboboxEmpty className={resolvedClassNames.empty}>{labels.empty}</ComboboxEmpty>
        <ScrollArea viewportClassName={resolvedClassNames.options}>
        <ComboboxList>
          {normalizedOptions.map((option) => (
            <ComboboxItem
              key={option.value}
              value={option.value}
              label={getOptionLabel(option)}
              disabled={option.disabled}
              className={cn(
                resolvedClassNames.option,
                value.includes(option.value) && resolvedClassNames.optionSelected,
              )}
            >
              {showCheckboxes && (
                <span className={resolvedClassNames.checkbox} aria-hidden>
                  <ComboboxItemIndicator className={resolvedClassNames.checkboxIndicator}>
                    <Check className="size-3" />
                  </ComboboxItemIndicator>
                </span>
              )}
              {renderOption ? (
                <span className={resolvedClassNames.optionLabel}>{renderOption(option)}</span>
              ) : (
                <>
                  {renderOptionIcon(option, resolvedClassNames)}
                  <span className={resolvedClassNames.optionLabel}>{getOptionLabel(option)}</span>
                </>
              )}
            </ComboboxItem>
          ))}
        </ComboboxList>
        </ScrollArea>
      </ComboboxContent>
    </Combobox>
  );
});
