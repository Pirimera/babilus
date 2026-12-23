import * as React from 'react';
import type { VariantProps } from 'class-variance-authority';
import { cn } from "@publikit/utils";
import type { ReactNode } from 'react';
import { badgeContentVariants, badgeVariants } from './badge-variants';

/**
 * Formats a badge number for display.
 * Numbers greater than 99 are displayed as "99+".
 *
 * @internal
 */
function formatBadgeNumber(value: number): string {
  return value > 99 ? '99+' : String(value);
}

export type BadgeVariant = VariantProps<typeof badgeVariants>['variant'];
export type BadgeSize = VariantProps<typeof badgeVariants>['size'];
export type BadgePosition = VariantProps<typeof badgeVariants>['position'];

export interface BadgeClassNames {
  root?: string;
  content?: string;
}

/**
 * Props for Badge component
 */
export interface BadgeProps
  extends Omit<React.HTMLAttributes<HTMLSpanElement>, 'children'>,
    VariantProps<typeof badgeVariants> {
  /** Badge content - can be a number (auto-formatted) or custom content */
  children?: ReactNode;
  /** Number value (will be formatted automatically) */
  value?: number | null;
  /** Whether to show badge even when value is 0 */
  showZero?: boolean;
  /** Custom className for the badge content */
  contentClassName?: string;
  /** Slot-level class overrides. */
  classNames?: BadgeClassNames;
  /** Accessible label for non-text or formatted badge content. */
  'aria-label'?: string;
}

/**
 * Badge Component
 *
 * A flexible, reusable badge component for displaying counts, status, or labels.
 * Supports number formatting (99+), absolute positioning, and various sizes.
 *
 * @example
 * ```tsx
 * // Count badge with number formatting
 * <Badge value={5} variant="count" />
 * <Badge value={100} variant="count" /> // Displays "99+"
 *
 * // Absolute positioned badge (for overlays)
 * <div className="relative">
 *   <Icon />
 *   <Badge value={12} position="top-end" />
 * </div>
 *
 * // Custom content
 * <Badge variant="status">New</Badge>
 *
 * // Inline badge
 * <Badge value={3} variant="count" position="inline" />
 * ```
 */
function BadgeInner({
  children,
  value,
  variant = 'default',
  size = 'sm',
  position = 'inline',
  showZero = false,
  className,
  contentClassName,
  classNames,
  'aria-label': ariaLabel,
  ...props
}: BadgeProps) {
  const shouldShow =
    value !== null && value !== undefined
      ? value > 0 || showZero
      : children !== undefined && children !== null;

  if (!shouldShow) {
    return null;
  }

  const displayContent =
    value !== null && value !== undefined
      ? formatBadgeNumber(value)
      : children;

  return (
    <span
      className={cn(badgeVariants({ variant, size, position }), classNames?.root, className)}
      aria-label={ariaLabel ?? (typeof displayContent === 'string' ? displayContent : undefined)}
      data-slot="badge"
      data-variant={variant}
      data-size={size}
      {...props}
    >
      <span
        className={cn(badgeContentVariants({ size }), classNames?.content, contentClassName)}
        data-slot="badge-content"
      >
        {displayContent}
      </span>
    </span>
  );
}
BadgeInner.displayName = 'Badge';

export const Badge = React.memo(BadgeInner);
