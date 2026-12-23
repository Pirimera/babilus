import { Progress as ProgressPrimitive } from '@ui-sdk/react/progress';
import { cn } from '@publikit/utils';

export interface ProgressRingClassNames {
  root?: string;
  track?: string;
  indicator?: string;
}

export interface ProgressRingProps {
  /** Progress, 0–100 (clamped); `null` is indeterminate (work whose length is unknown). */
  value: number | null;
  /** Accessible name of the progressbar. */
  label: string;
  className?: string;
  classNames?: ProgressRingClassNames;
}

const RADIUS = 5.5;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;
/** Share of the ring an indeterminate arc covers while it turns. */
const INDETERMINATE_ARC = 0.3;

/**
 * Compact circular progress, icon-sized; scale it with `className`. The bar form is
 * `Progress`. Both sit on the same UI SDK primitive, so they announce alike.
 */
export function ProgressRing({ value, label, className, classNames }: ProgressRingProps) {
  const clamped = value === null ? null : Math.min(100, Math.max(0, value));
  const filled = clamped === null ? INDETERMINATE_ARC : clamped / 100;
  return (
    <ProgressPrimitive
      value={clamped}
      aria-label={label}
      className={cn('inline-flex size-3.5 shrink-0', classNames?.root, className)}
    >
      <svg
        viewBox="0 0 14 14"
        aria-hidden="true"
        data-slot="progress-ring"
        className={cn(
          'size-full -rotate-90',
          clamped === null && 'animate-spin motion-reduce:animate-pulse',
        )}
      >
        <circle
          cx="7"
          cy="7"
          r={RADIUS}
          fill="none"
          strokeWidth="2"
          className={cn('stroke-muted', classNames?.track)}
        />
        <circle
          cx="7"
          cy="7"
          r={RADIUS}
          fill="none"
          strokeWidth="2"
          strokeLinecap="round"
          strokeDasharray={CIRCUMFERENCE}
          strokeDashoffset={CIRCUMFERENCE * (1 - filled)}
          className={cn('stroke-primary transition-[stroke-dashoffset] duration-300', classNames?.indicator)}
        />
      </svg>
    </ProgressPrimitive>
  );
}
