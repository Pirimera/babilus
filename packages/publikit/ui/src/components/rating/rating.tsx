import type { ComponentType } from 'react';
import { Rating as RatingPrimitive, RatingItem } from '@ui-sdk/react/rating';
import { Star } from 'lucide-react';
import { cn } from '@publikit/utils';
import { useComponentLabels } from '../../labels/ui-labels-context';

export type RatingSize = 'sm' | 'md' | 'lg';

export interface RatingLabels {
  /** Accessible label per star. `{value}` and `{max}` are replaced. Default: `Rate {value} out of {max}`. */
  item?: string;
}

export interface RatingClassNames {
  root?: string;
  item?: string;
  itemFilled?: string;
  itemEmpty?: string;
  icon?: string;
  value?: string;
}

export interface RatingSlots {
  icon?: ComponentType<{ className?: string }>;
}

export interface RatingProps {
  value?: number;
  onValueChange: (value: number | undefined) => void;
  /** Number of stars. Default: `5`. */
  max?: number;
  size?: RatingSize;
  /** Clicking the current value clears it. Default: `true`. */
  clearable?: boolean;
  /** Show `value / max` next to the stars. Default: `true`. */
  showValue?: boolean;
  disabled?: boolean;
  /** Names the group of stars. */
  'aria-label'?: string;
  className?: string;
  classNames?: RatingClassNames;
  labels?: RatingLabels;
  slots?: RatingSlots;
}


const SIZE_CLASS_NAMES: Record<RatingSize, string> = {
  sm: 'h-4 w-4',
  md: 'h-5 w-5',
  lg: 'h-6 w-6',
};

function formatItemLabel(template: string, value: number, max: number): string {
  return template.replace('{value}', String(value)).replace('{max}', String(max));
}

/** Star rating as a radio group: arrow keys move between stars, hover previews, and pressing the current star clears it. */
export function Rating({
  value,
  onValueChange,
  max = 5,
  size = 'md',
  clearable = true,
  showValue = true,
  disabled,
  'aria-label': ariaLabel,
  className,
  classNames,
  labels: labelsProp,
  slots,
}: RatingProps) {
  const labels = useComponentLabels('rating', labelsProp);
  const Icon = slots?.icon ?? Star;
  const itemLabel = labels.item;

  return (
    <div className={cn('flex items-center gap-2', classNames?.root, className)} data-slot="rating">
      <RatingPrimitive
        value={value ?? null}
        onValueChange={(next) => onValueChange(next ?? undefined)}
        max={max}
        deselectable={clearable}
        disabled={disabled}
        aria-label={ariaLabel}
        getValueLabel={(score, count) => formatItemLabel(itemLabel, score, count)}
        className="flex items-center gap-1 data-[disabled]:opacity-50"
      >
        <RatingItem
          data-slot="rating-item"
          className={(item) =>
            cn(
              'cursor-pointer rounded-sm transition-colors duration-150 [&_[role=radio]]:outline-none has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring has-[:focus-visible]:ring-offset-2',
              item.disabled && 'cursor-not-allowed',
              item.fill > 0
                ? cn('text-amber-500 hover:text-amber-600 dark:text-amber-400 dark:hover:text-amber-300', classNames?.itemFilled)
                : cn('text-muted-foreground hover:text-amber-500/50 dark:hover:text-amber-400/50', classNames?.itemEmpty),
              classNames?.item,
            )
          }
        >
          {(item) => (
            <Icon className={cn('block', SIZE_CLASS_NAMES[size], item.fill > 0 && 'fill-current', classNames?.icon)} />
          )}
        </RatingItem>
      </RatingPrimitive>
      {showValue && value !== undefined && (
        <span className={cn('text-xs text-muted-foreground', classNames?.value)} data-slot="rating-value">
          {value} / {max}
        </span>
      )}
    </div>
  );
}

Rating.displayName = 'Rating';
