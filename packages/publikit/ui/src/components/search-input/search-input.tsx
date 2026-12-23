import { useEffect, useRef, useState, type ComponentType } from 'react';
import { InputClear, InputGroup } from '@ui-sdk/react/input';
import { Search, X } from 'lucide-react';
import { cn } from '@publikit/utils';
import { useUiLabels, useComponentLabels } from '../../labels/ui-labels-context';
import { Input } from '../../parts/input';

/** Field shape. `pill` is a compact rounded-full field for filter bars. */
export type SearchInputVariant = 'default' | 'pill';

export interface SearchInputLabels {
  placeholder?: string;
  /** Accessible name of the clear button. Default: base `clear` label. */
  clear?: string;
}

export interface SearchInputClassNames {
  root?: string;
  icon?: string;
  input?: string;
  clear?: string;
}

export interface SearchInputSlots {
  icon?: ComponentType<{ className?: string }>;
}

export interface SearchInputProps {
  value: string;
  onValueChange: (value: string) => void;
  /** Delay before `onValueChange` fires while typing. `0` reports every keystroke. Default: `0`. */
  debounceMs?: number;
  variant?: SearchInputVariant;
  disabled?: boolean;
  className?: string;
  classNames?: SearchInputClassNames;
  labels?: SearchInputLabels;
  slots?: SearchInputSlots;
  /** Names the field; prefer a visible `<label htmlFor={id}>` or `aria-labelledby`. */
  id?: string;
  'aria-label'?: string;
  'aria-labelledby'?: string;
}


const VARIANT_INPUT_CLASS_NAMES: Record<SearchInputVariant, string> = {
  default: '',
  pill: 'h-8 rounded-full text-sm focus-visible:ring-0 focus-visible:ring-offset-0 focus-visible:border-primary',
};

/**
 * Search field with a leading icon, a clear button and optional debounced change
 * reporting. Clearing (button or Escape) reports at once, bypassing the debounce.
 */
export function SearchInput({
  value,
  onValueChange,
  debounceMs = 0,
  variant = 'default',
  disabled,
  className,
  classNames,
  labels: labelsProp,
  slots,
  id,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
}: SearchInputProps) {
  const labels = useComponentLabels('searchInput', labelsProp);
  // Keystrokes live in a draft tagged with the committed value they started
  // from, so a new value from the parent takes over without a syncing effect.
  const [draft, setDraft] = useState<{ from: string; value: string } | null>(null);
  const localValue = draft && draft.from === value ? draft.value : value;
  const Icon = slots?.icon ?? Search;
  const baseLabels = useUiLabels();

  const onValueChangeRef = useRef(onValueChange);
  useEffect(() => {
    onValueChangeRef.current = onValueChange;
  }, [onValueChange]);

  useEffect(() => {
    if (debounceMs <= 0 || localValue === value) return;
    const timeoutId = window.setTimeout(() => onValueChangeRef.current(localValue), debounceMs);
    return () => window.clearTimeout(timeoutId);
  }, [debounceMs, localValue, value]);

  const handleChange = (next: string, immediate: boolean) => {
    if (debounceMs <= 0 || immediate) {
      setDraft(null);
      onValueChange(next);
      return;
    }
    setDraft({ from: value, value: next });
  };

  return (
    <InputGroup className={cn('relative', classNames?.root, className)}>
      <Icon
        className={cn(
          'pointer-events-none absolute start-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground',
          classNames?.icon,
        )}
      />
      <Input
        type="search"
        id={id}
        // Without a label of its own, the field is named by its placeholder ("Search…").
        aria-label={ariaLabel ?? (ariaLabelledBy || id ? undefined : labels.placeholder)}
        aria-labelledby={ariaLabelledBy}
        value={localValue}
        disabled={disabled}
        placeholder={labels.placeholder}
        onValueChange={(next, details) => handleChange(next, details.reason !== 'input-change')}
        className={cn(
          'ps-8 pe-8 [&::-webkit-search-cancel-button]:hidden',
          VARIANT_INPUT_CLASS_NAMES[variant],
          classNames?.input,
        )}
      />
      <InputClear
        aria-label={labelsProp?.clear ?? baseLabels.clear}
        className={cn(
          'absolute end-1.5 top-1/2 inline-flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          classNames?.clear,
        )}
      >
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </InputClear>
    </InputGroup>
  );
}

SearchInput.displayName = 'SearchInput';
