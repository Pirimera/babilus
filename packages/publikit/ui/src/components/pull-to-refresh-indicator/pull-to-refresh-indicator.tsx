import type React from 'react';
import { RefreshCw } from 'lucide-react';
import { cn } from "@publikit/utils";
import { useComponentLabels } from '../../labels/ui-labels-context';

export interface PullToRefreshIndicatorClassNames {
  root?: string;
  bubble?: string;
  icon?: string;
}

export interface PullToRefreshIndicatorSlots {
  refreshIcon?: React.ComponentType<{ className?: string; style?: React.CSSProperties }>;
}

export interface PullToRefreshIndicatorLabels {
  pulling?: string;
  ready?: string;
  refreshing?: string;
}

export interface PullToRefreshIndicatorProps {
  pullDistance: number;
  pullProgress: number;
  isRefreshing: boolean;
  isPulling: boolean;
  className?: string;
  classNames?: PullToRefreshIndicatorClassNames;
  labels?: PullToRefreshIndicatorLabels;
  slots?: PullToRefreshIndicatorSlots;
}

/** Where the indicator rests while refreshing, in px from the top. */
const REFRESHING_TOP = 16;

export function PullToRefreshIndicator({
  pullDistance,
  pullProgress,
  isRefreshing,
  isPulling,
  className,
  classNames,
  labels: labelsProp,
  slots,
}: PullToRefreshIndicatorProps) {
  const labels = useComponentLabels('pullToRefresh', labelsProp);
  const isVisible = pullDistance > 10 || isRefreshing;
  const Icon = slots?.refreshIcon ?? RefreshCw;
  const label = isRefreshing
    ? labels.refreshing
    : pullProgress >= 1
      ? labels.ready
      : labels.pulling;
  
  if (!isVisible) return null;

  // While refreshing it rests fully opaque in view, whatever the pull left behind.
  const top = isRefreshing ? Math.max(Math.min(pullDistance - 40, 60), REFRESHING_TOP) : Math.min(pullDistance - 40, 60);
  const opacity = isRefreshing ? 1 : Math.min(pullProgress * 1.5, 1);

  return (
    <div
      className={cn(
        'absolute left-1/2 -translate-x-1/2 z-50',
        'flex items-center justify-center',
        'transition-transform duration-200 ease-out',
        classNames?.root,
        className,
      )}
      role="status"
      data-slot="pull-to-refresh-indicator"
      data-pulling={isPulling}
      data-refreshing={isRefreshing}
      data-ready={pullProgress >= 1}
      style={{ top, opacity }}
    >
      <div
        className={cn(
          'w-10 h-10 rounded-full',
          'bg-background/95 backdrop-blur-sm',
          'border border-border/50',
          'shadow-lg shadow-black/10',
          'flex items-center justify-center',
          'transition-all duration-200',
          pullProgress >= 1 && !isRefreshing && 'scale-110 bg-primary/10 border-primary/30',
          classNames?.bubble,
        )}
        data-slot="pull-to-refresh-bubble"
      >
        <Icon
          className={cn(
            'h-5 w-5 text-muted-foreground transition-all duration-200',
            pullProgress >= 1 && 'text-primary',
            isRefreshing && 'animate-spin text-primary',
            classNames?.icon,
          )}
          style={{
            transform: isRefreshing 
              ? 'rotate(0deg)' 
              : `rotate(${pullProgress * 180}deg)`,
          }}
          data-slot="pull-to-refresh-icon"
          aria-hidden
        />
      </div>
      <span className="sr-only">{label}</span>
    </div>
  );
}
