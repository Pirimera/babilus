import type { CSSProperties } from 'react';
import { cn } from '@publikit/utils';
import { Checkbox } from '../../parts/checkbox';
import { ScrollArea } from '../../parts/scroll-area';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../../parts/table';
import { GRID_COLUMN_CLASSES, toGridColumnCount, type GridColumnCount } from './grid-columns';
import { useUiLabels } from '../../labels/ui-labels-context';

export interface CardSkeletonProps {
  className?: string;
  style?: CSSProperties;
}

/** Shimmering placeholder shaped like a media card (thumbnail, title, meta, tags). */
export function CardSkeleton({ className, style }: CardSkeletonProps) {
  return (
    <div
      className={cn('group relative overflow-hidden rounded-xl border border-border bg-card', className)}
      style={style}
      aria-hidden
    >
      <div className="absolute inset-0 -translate-x-full animate-[shimmer_2s_infinite] bg-gradient-to-r from-transparent via-foreground/10 to-transparent z-10" />
      <div className="relative aspect-video overflow-hidden bg-surface-1">
        <div className="absolute inset-0 bg-muted animate-pulse" />
        <div className="absolute start-2 top-2 h-6 w-16 rounded-md bg-muted/50 animate-pulse" />
      </div>
      <div className="p-3 space-y-3">
        <div className="space-y-2">
          <div className="h-4 w-full rounded bg-muted animate-pulse" />
          <div className="h-4 w-2/3 rounded bg-muted animate-pulse" />
        </div>
        <div className="flex items-center gap-3">
          <div className="h-3 w-16 rounded bg-muted animate-pulse" />
          <div className="h-3 w-20 rounded bg-muted animate-pulse" />
        </div>
        <div className="flex gap-1">
          <div className="h-5 w-12 rounded-full bg-muted animate-pulse" />
          <div className="h-5 w-16 rounded-full bg-muted animate-pulse" />
        </div>
      </div>
    </div>
  );
}

export interface CardGridSkeletonProps {
  count?: number;
  columns?: GridColumnCount | number;
  className?: string;
  role?: string;
  'aria-label'?: string;
  'aria-busy'?: boolean;
}

// Display per breakpoint, literal for Tailwind: [shown, hidden].
const BREAKPOINT_DISPLAY = {
  base: ['block', 'hidden'],
  sm: ['sm:block', 'sm:hidden'],
  lg: ['lg:block', 'lg:hidden'],
  xl: ['xl:block', 'xl:hidden'],
} as const;

type GridBreakpoint = keyof typeof BREAKPOINT_DISPLAY;

/** Columns shown from each breakpoint up, mirroring `GRID_COLUMN_CLASSES`. */
const GRID_COLUMN_STEPS: Record<GridColumnCount, ReadonlyArray<readonly [GridBreakpoint, number]>> = {
  1: [['base', 1]],
  2: [['base', 1], ['sm', 2]],
  3: [['base', 1], ['sm', 2], ['lg', 3]],
  4: [['base', 1], ['sm', 2], ['lg', 3], ['xl', 4]],
  5: [['base', 1], ['sm', 2], ['lg', 3], ['xl', 5]],
  6: [['base', 1], ['sm', 2], ['lg', 3], ['xl', 6]],
};

/**
 * The grid keeps the same number of whole rows at every breakpoint (`count / columns`):
 * hides card `index` where it would start a partial or extra row.
 */
function fullRowsClassName(index: number, count: number, columns: GridColumnCount): string {
  const rows = Math.max(1, Math.floor(count / columns));
  return GRID_COLUMN_STEPS[columns]
    .map(([breakpoint, shown]) => BREAKPOINT_DISPLAY[breakpoint][index < rows * shown ? 0 : 1])
    .join(' ');
}

/** Grid of `CardSkeleton`s using the same column classes as card grids; only whole rows show. */
export function CardGridSkeleton({ count = 8, columns = 4, className, ...rest }: CardGridSkeletonProps) {
  const columnCount = toGridColumnCount(columns);
  return (
    <div className={cn('p-6', className)} {...rest}>
      <div className={cn('grid gap-4', GRID_COLUMN_CLASSES[columnCount])}>
        {Array.from({ length: count }).map((_, i) => (
          <CardSkeleton
            key={i}
            className={cn('animate-fade-in', fullRowsClassName(i, count, columnCount))}
            style={{ animationDelay: `${i * 50}ms` }}
          />
        ))}
      </div>
    </div>
  );
}

export type LoadingStateVariant = 'grid' | 'table' | 'list' | 'timeline' | 'columns' | 'spinner';

export interface LoadingStateProps {
  variant?: LoadingStateVariant;
  className?: string;
  /** Column count for `grid` / `columns`. */
  columns?: GridColumnCount | number;
  rows?: number;
  /** `table`: leading checkbox column. */
  showCheckbox?: boolean;
  /** `table`: one placeholder cell per column. */
  tableColumns?: Array<{ key: string; label: string }>;
  /** Accessible name (and visible text for `spinner`), e.g. "Loading…". */
  label?: string;
}

/** Skeleton or spinner matching the layout that is loading. */
export function LoadingState({
  variant = 'grid',
  className,
  columns = 4,
  rows = 5,
  showCheckbox = false,
  tableColumns,
  label,
}: LoadingStateProps) {
  const defaultLabel = useUiLabels().loading;
  const status = { role: 'status', 'aria-busy': true, 'aria-label': label ?? defaultLabel } as const;
  if (variant === 'grid') {
    const columnCount = toGridColumnCount(columns);
    return (
      <CardGridSkeleton count={rows * columnCount} columns={columnCount} className={className} {...status} />
    );
  }

  if (variant === 'table') {

    return (
      <div className={cn('p-6', className)} {...status}>
        <div className="rounded-lg border border-border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                {showCheckbox && (
                  <TableHead className="w-12">
                    <Checkbox disabled aria-hidden tabIndex={-1} />
                  </TableHead>
                )}
                {tableColumns?.map((col) => (
                  <TableHead key={col.key}>
                    <div className="h-4 w-24 animate-pulse rounded bg-muted-foreground/20" />
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {Array.from({ length: rows }, (_, i) => (
                <TableRow key={i}>
                  {showCheckbox && (
                    <TableCell>
                      <div className="h-4 w-4 animate-pulse rounded bg-muted-foreground/20" />
                    </TableCell>
                  )}
                  {tableColumns?.map((col) => (
                    <TableCell key={col.key}>
                      <div className="h-4 w-24 animate-pulse rounded bg-muted-foreground/20" />
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </div>
    );
  }

  if (variant === 'list') {
    return (
      <div className={cn('p-6', className)} {...status}>
        <div>
          {Array.from({ length: rows }, (_, i) => (
            <div key={i} className="mb-2 flex animate-pulse gap-4 border-b border-border px-4 py-3">
              <div className="flex-1 space-y-2">
                <div className="h-4 w-3/4 rounded bg-muted" />
                <div className="h-3 w-1/2 rounded bg-muted" />
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (variant === 'timeline') {
    return (
      <div className={cn('p-6', className)} {...status}>
        <div className="space-y-4">
          {Array.from({ length: rows }, (_, i) => (
            <div key={i} className="flex animate-pulse gap-4">
              <div className="h-10 w-10 rounded-full bg-muted" />
              <div className="flex-1 space-y-2">
                <div className="h-4 w-3/4 rounded bg-muted" />
                <div className="h-3 w-1/2 rounded bg-muted" />
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (variant === 'columns') {
    const columnCount = typeof columns === 'number' ? columns : 3;
    
    return (
      <div className={cn('p-6', className)} {...status}>
        <ScrollArea orientation="horizontal" constrainContentWidth={false} contentClassName="flex w-max gap-4 pb-4">
          {Array.from({ length: columnCount }, (_, i) => (
            <div key={i} className="w-80 shrink-0 animate-pulse space-y-4">
              <div className="h-8 w-32 rounded-lg bg-muted" />
              <div className="space-y-2">
                {Array.from({ length: 3 }, (_, j) => (
                  <div key={j} className="h-32 rounded-lg border border-border bg-card" />
                ))}
              </div>
            </div>
          ))}
        </ScrollArea>
      </div>
    );
  }

  if (variant === 'spinner') {
    return (
      <div className={cn('p-6', className)} {...status}>
        <div className="flex h-full items-center justify-center rounded-xl border border-border bg-surface-1">
          <div className="text-center">
            <div aria-hidden className="mb-4 inline-block h-12 w-12 animate-spin rounded-full border-4 border-primary border-t-transparent" />
            {label && <p className="text-muted-foreground">{label}</p>}
          </div>
        </div>
      </div>
    );
  }

  return null;
}

