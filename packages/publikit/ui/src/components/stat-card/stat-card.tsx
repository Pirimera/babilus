import type { ComponentType, ReactNode } from 'react';
import { cva } from 'class-variance-authority';
import { ArrowDownRight, ArrowUpRight } from 'lucide-react';
import { cn } from '@publikit/utils';
import { Card } from '../../parts/card';
import { InfoTooltip } from '../info-tooltip';
import { useUiLabels } from '../../labels/ui-labels-context';

export type StatCardTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

export interface StatCardTrend {
  /** The change, formatted by the host: `12%`, `+3`. */
  value: string;
  direction: 'up' | 'down';
  /** Whether the change is good news; colours the trend. Default: up is good. */
  sentiment?: 'positive' | 'negative' | 'neutral';
}

export interface StatCardProps {
  /** What the number counts. */
  label: ReactNode;
  /** The number, formatted by the host (`useNumberFormat`, bytes, a duration). */
  value: ReactNode;
  /** A Lucide icon or any component that takes `className`. */
  icon?: ComponentType<{ className?: string }>;
  /** Colour of the icon tile. */
  tone?: StatCardTone;
  /** A line under the value: the period, what is included. */
  description?: ReactNode;
  trend?: StatCardTrend;
  /** Longer explanation behind an info icon next to the label. */
  info?: ReactNode;
  /** `sm` for dense rows (a dashboard strip), `md` for overview pages. */
  size?: 'sm' | 'md';
  className?: string;
}

const iconTileVariants = cva('flex shrink-0 items-center justify-center rounded-lg', {
  variants: {
    tone: {
      neutral: 'bg-muted text-muted-foreground',
      primary: 'bg-primary/10 text-primary',
      success: 'bg-success/10 text-success',
      warning: 'bg-warning/10 text-warning',
      danger: 'bg-destructive/10 text-destructive',
    },
    size: {
      sm: 'h-8 w-8 [&_svg]:h-4 [&_svg]:w-4',
      md: 'h-10 w-10 [&_svg]:h-5 [&_svg]:w-5',
    },
  },
  defaultVariants: { tone: 'neutral', size: 'md' },
});

const SENTIMENT_CLASS = {
  positive: 'text-success',
  negative: 'text-destructive',
  neutral: 'text-muted-foreground',
} as const;

/**
 * One figure on a dashboard or an overview page: label, value, an optional
 * icon tile, description and trend. The host formats the value and the trend.
 */
export function StatCard({
  label,
  value,
  icon: Icon,
  tone = 'neutral',
  description,
  trend,
  info,
  size = 'md',
  className,
}: StatCardProps) {
  const { statTrendUp, statTrendDown } = useUiLabels();
  const sentiment = trend ? (trend.sentiment ?? (trend.direction === 'up' ? 'positive' : 'negative')) : 'neutral';
  const TrendIcon = trend?.direction === 'down' ? ArrowDownRight : ArrowUpRight;

  return (
    <Card className={cn(size === 'sm' ? 'p-3' : 'p-5', className)}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <p className={cn('flex items-center font-medium text-muted-foreground', size === 'sm' ? 'text-xs' : 'text-sm')}>
            <span className="truncate">{label}</span>
            {info ? <InfoTooltip>{info}</InfoTooltip> : null}
          </p>
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <p className={cn('font-bold tracking-tight tabular-nums', size === 'sm' ? 'text-xl' : 'text-2xl')}>{value}</p>
            {trend ? (
              <span className={cn('inline-flex items-center gap-0.5 text-xs font-medium', SENTIMENT_CLASS[sentiment])}>
                <TrendIcon className="h-3 w-3" aria-hidden />
                <span aria-hidden>{trend.value}</span>
                <span className="sr-only">
                  {trend.direction === 'down' ? statTrendDown(trend.value) : statTrendUp(trend.value)}
                </span>
              </span>
            ) : null}
          </div>
          {description ? <p className="text-xs text-muted-foreground">{description}</p> : null}
        </div>
        {Icon ? (
          <div className={iconTileVariants({ tone, size })} aria-hidden>
            <Icon />
          </div>
        ) : null}
      </div>
    </Card>
  );
}
