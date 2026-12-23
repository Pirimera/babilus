import * as React from "react";
import {
  Progress as ProgressPrimitive,
  ProgressIndicator,
  ProgressLabel as ProgressLabelPrimitive,
  ProgressTrack,
  ProgressValue as ProgressValuePrimitive,
} from "@ui-sdk/react/progress";

import { cn } from "@publikit/utils";

export type ProgressProps = Omit<React.ComponentProps<typeof ProgressPrimitive>, "value"> & {
  /** Percent within `min`…`max`; `null` is indeterminate (work whose length is unknown). */
  value: number | null;
  /** Classes for the bar (height, corners, track colour). `className` styles the outer box. */
  trackClassName?: string;
  /** Classes for the filled part, e.g. a status colour. */
  indicatorClassName?: string;
  /** Optional `ProgressLabel` / `ProgressValue`, shown on one line above the bar. */
  children?: React.ReactNode;
};
export type ProgressLabelProps = React.ComponentProps<typeof ProgressLabelPrimitive>;
export type ProgressValueProps = React.ComponentProps<typeof ProgressValuePrimitive>;

/**
 * The SDK sizes the indicator inline from the value and leaves it unstyled when
 * the value is `null`; the indeterminate state is drawn here as a segment that
 * sweeps from the track's start to its end (logical, so it follows RTL).
 */
function Progress({ className, trackClassName, indicatorClassName, children, ...props }: ProgressProps) {
  return (
    <ProgressPrimitive
      data-slot="progress"
      className={cn("flex w-full flex-wrap items-center justify-between gap-x-2 gap-y-1.5", className)}
      {...props}
    >
      {children}
      <ProgressTrack className={cn("relative h-4 w-full overflow-hidden rounded-full bg-primary/20", trackClassName)}>
        <ProgressIndicator
          className={cn(
            "h-full bg-primary transition-[width]",
            "data-[indeterminate]:w-2/5 data-[indeterminate]:animate-progress-indeterminate",
            "motion-reduce:data-[indeterminate]:w-full motion-reduce:data-[indeterminate]:animate-pulse",
            indicatorClassName,
          )}
        />
      </ProgressTrack>
    </ProgressPrimitive>
  );
}

/** Visible name of the bar. Without one, name the bar with `aria-label` on `Progress`. */
function ProgressLabel({ className, ...props }: ProgressLabelProps) {
  return <ProgressLabelPrimitive className={cn("text-sm font-medium", className)} {...props} />;
}

/** The formatted value, at the inline end of the label line. Screen readers already hear it. */
function ProgressValue({ className, ...props }: ProgressValueProps) {
  return (
    <ProgressValuePrimitive className={cn("ms-auto text-sm text-muted-foreground tabular-nums", className)} {...props} />
  );
}

export { Progress, ProgressLabel, ProgressValue };
