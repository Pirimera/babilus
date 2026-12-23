/**
 * Responsive grid classes shared by card grids and their skeletons:
 * 1 column on mobile, growing to `count` columns at `xl`.
 */
export const GRID_COLUMN_CLASSES = {
  1: 'grid-cols-1',
  2: 'grid-cols-1 sm:grid-cols-2',
  3: 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3',
  4: 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4',
  5: 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5',
  6: 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6',
} as const;

export const GRID_GAP_CLASSES = {
  sm: 'gap-2',
  md: 'gap-4',
  lg: 'gap-6',
} as const;

export type GridColumnCount = keyof typeof GRID_COLUMN_CLASSES;
export type GridGapSize = keyof typeof GRID_GAP_CLASSES;

/** Clamp any number to a supported column count (falls back to 4). */
export function toGridColumnCount(columns: number | undefined): GridColumnCount {
  return typeof columns === 'number' && columns >= 1 && columns <= 6
    ? (Math.round(columns) as GridColumnCount)
    : 4;
}
