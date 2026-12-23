import type { ReactNode } from 'react';
import { cn } from '@publikit/utils';

export interface EmptyStateProps {
  message: ReactNode;
  /** Shown above the message. */
  icon?: ReactNode;
  /** Button or link under the message. */
  action?: ReactNode;
  className?: string;
  /** Height class of the dashed box (default `h-64`). */
  height?: string;
}

/** Dashed placeholder for a view or list with nothing to show. */
export function EmptyState({ message, icon, action, className, height = 'h-64' }: EmptyStateProps) {
  return (
    <div className={cn('p-6', className)} data-slot="empty-state">
      <div
        className={cn(
          'flex items-center justify-center rounded-xl border border-dashed border-border bg-surface-1',
          height,
        )}
      >
        <div className="text-center">
          {icon && <div className="mb-4 flex justify-center">{icon}</div>}
          <p className="text-muted-foreground">{message}</p>
          {action && <div className="mt-4 flex justify-center">{action}</div>}
        </div>
      </div>
    </div>
  );
}
