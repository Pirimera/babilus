import type { ComponentProps, ReactNode } from 'react';
import { ChevronDown, ChevronsLeftRight, ChevronUp } from 'lucide-react';
import {
  NumberInput,
  NumberInputControl,
  NumberInputDecrement,
  NumberInputGroup,
  NumberInputIncrement,
  NumberInputScrubArea,
  NumberInputScrubAreaCursor,
} from '@ui-sdk/react/number-input';
import { cn } from '@publikit/utils';
import { useUiLabels } from '../../labels/ui-labels-context';

export interface NumberScrubberProps
  extends Omit<ComponentProps<typeof NumberInputControl>, 'onChange' | 'className' | 'min' | 'max' | 'step'> {
  value: number;
  onChange: (value: number) => void;
  /** Drag it sideways to change the value. */
  label?: ReactNode;
  suffix?: ReactNode;
  min?: number;
  max?: number;
  /** Step size for drag, spinner, and keyboard (default: 1). Shift moves ten steps, Alt a tenth. */
  step?: number;
  /** Show increment/decrement controls (default: true) */
  showSpinners?: boolean;
  disabled?: boolean;
  /** On the outermost element, for sizing: it takes `min-w-0 flex-1` by default, so it shares a flex row. */
  className?: string;
}

const DISPLAY_FORMAT: Intl.NumberFormatOptions = { maximumFractionDigits: 2, useGrouping: false };

const spinnerClassName =
  'flex h-1/2 w-full items-center justify-center rounded-sm text-muted-foreground hover:bg-muted hover:text-foreground data-[disabled]:opacity-30';

function clamp(value: number, min?: number, max?: number): number {
  let next = value;
  if (min !== undefined) next = Math.max(min, next);
  if (max !== undefined) next = Math.min(max, next);
  return next;
}

/** Compact numeric field for property panels: drag the label to scrub, type, or step with keys and spinners. */
function NumberScrubber({
  className,
  value,
  onChange,
  label,
  suffix,
  min,
  max,
  step = 1,
  showSpinners = true,
  disabled,
  ...controlProps
}: NumberScrubberProps) {
  const { increment, decrement } = useUiLabels();

  return (
    <NumberInput
      value={value}
      onValueChange={(next) => {
        if (next === null) return;
        const clamped = clamp(next, min, max);
        if (clamped !== value) onChange(clamped);
      }}
      min={min}
      max={max}
      step={step}
      format={DISPLAY_FORMAT}
      disabled={disabled}
      // The root is the element a parent lays out: it shares flex rows and fills grid cells.
      className={cn('min-w-0 flex-1', className)}
    >
      <NumberInputGroup
        className={cn(
          // The field uses w-0 so number fields can shrink.
          'group/scrubber relative box-border flex h-7 w-full min-w-0 items-center gap-0.5 overflow-hidden rounded-md border border-border/20 bg-muted/10 px-1.5 transition-colors',
          'focus-within:border-primary/50 focus-within:bg-muted/20',
          'data-[disabled]:pointer-events-none data-[disabled]:opacity-50',
        )}
      >
        {label != null && label !== '' && (
          <NumberInputScrubArea
            className={cn(
              'shrink-0 select-none text-[10px] font-medium leading-none text-muted-foreground',
              !disabled && 'cursor-ew-resize hover:text-foreground',
            )}
          >
            {label}
            <NumberInputScrubAreaCursor className="z-50 -ms-2 -mt-2 text-foreground drop-shadow">
              <ChevronsLeftRight className="size-4" aria-hidden="true" />
            </NumberInputScrubAreaCursor>
          </NumberInputScrubArea>
        )}
        <NumberInputControl
          {...controlProps}
          className={cn(
            'h-full w-0 min-w-0 flex-1 border-0 bg-transparent px-0.5 font-mono text-[11px] leading-none text-foreground tabular-nums outline-none',
            'shadow-none ring-0 ring-offset-0 focus-visible:outline-none',
          )}
        />
        {suffix != null && suffix !== '' && (
          <span className="pointer-events-none shrink-0 select-none text-[10px] leading-none text-muted-foreground">
            {suffix}
          </span>
        )}
        {showSpinners && (
          <div className="flex w-3 shrink-0 flex-col self-stretch py-px opacity-60 transition-opacity group-hover/scrubber:opacity-100 group-focus-within/scrubber:opacity-100">
            <NumberInputIncrement tabIndex={-1} aria-label={increment} className={spinnerClassName}>
              <ChevronUp className="h-2.5 w-2.5" strokeWidth={2.5} aria-hidden="true" />
            </NumberInputIncrement>
            <NumberInputDecrement tabIndex={-1} aria-label={decrement} className={spinnerClassName}>
              <ChevronDown className="h-2.5 w-2.5" strokeWidth={2.5} aria-hidden="true" />
            </NumberInputDecrement>
          </div>
        )}
      </NumberInputGroup>
    </NumberInput>
  );
}

export { NumberScrubber };
