import { useState, type ComponentType } from 'react';
import { formatDistanceToNow, format, type Locale } from 'date-fns';
import { useLiveTimestamp } from '@publikit/hooks';
import { Clock } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipTrigger } from '../../parts/tooltip';
import { cn } from "@publikit/utils";

export interface LiveTimestampClassNames {
  root?: string;
  icon?: string;
  text?: string;
  tooltip?: string;
}

export interface LiveTimestampSlots {
  icon?: ComponentType<{ className?: string }>;
}

export interface LiveTimestampProps {
  date: Date | string;
  className?: string;
  /** Show the leading icon (`slots.icon`, default a clock). */
  showIcon?: boolean;
  /** Icon styling: `iconSize`, then `classNames.icon`. */
  classNames?: LiveTimestampClassNames;
  slots?: LiveTimestampSlots;
  /** Icon size (default `sm`). */
  iconSize?: 'xs' | 'sm' | 'md';
  /** date-fns locale for the default formatters. */
  locale?: Locale;
  /** Shown instead of formatter output when `date` is invalid. */
  fallback?: string;
  formatRelative?: (date: Date) => string;
  formatAbsolute?: (date: Date) => string;
}

const ICON_SIZES = {
  xs: 'h-2.5 w-2.5',
  sm: 'h-3 w-3',
  md: 'h-4 w-4',
};

export function LiveTimestamp({
  date,
  className,
  showIcon = false,
  classNames,
  slots,
  iconSize = 'sm',
  locale,
  fallback = '',
  formatRelative,
  formatAbsolute,
}: LiveTimestampProps) {
  const dateObj = typeof date === 'string' ? new Date(date) : date;
  const isValid = !Number.isNaN(dateObj.getTime());
  const [element, setElement] = useState<HTMLTimeElement | null>(null);

  useLiveTimestamp(dateObj, element);

  const relativeTime = !isValid
    ? fallback
    : formatRelative
      ? formatRelative(dateObj)
      : formatDistanceToNow(dateObj, { addSuffix: true, locale });
  const absoluteTime = !isValid
    ? fallback
    : formatAbsolute
      ? formatAbsolute(dateObj)
      : format(dateObj, 'PPPPp', { locale });

  const Icon = slots?.icon ?? Clock;
  const iconElement = showIcon ? (
    <Icon
      className={cn(ICON_SIZES[iconSize], 'shrink-0', classNames?.icon)}
      data-slot="live-timestamp-icon"
    />
  ) : null;

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <time
            ref={setElement}
            dateTime={isValid ? dateObj.toISOString() : undefined}
            aria-label={relativeTime || undefined}
            className={cn('inline-flex items-center gap-1.5', classNames?.root, className)}
            data-slot="live-timestamp"
          >
            {iconElement}
            <span className={cn('truncate', classNames?.text)} data-slot="live-timestamp-text">
              {relativeTime}
            </span>
          </time>
        }
      />
      <TooltipContent className={classNames?.tooltip}>
        <p>{absoluteTime}</p>
      </TooltipContent>
    </Tooltip>
  );
}
