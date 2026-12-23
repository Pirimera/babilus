import type { ComponentProps } from 'react';
import { cn } from '@publikit/utils';

export type StretchedButtonProps = ComponentProps<'button'>;

/**
 * The control that activates a whole card or row (stretched link).
 *
 * Wrap the item's title in it: its `::after` covers the nearest positioned
 * ancestor, so the card needs `relative`. Other controls in the card (menus,
 * checkboxes, `ItemActions`) stay siblings with `relative z-10` — never nest
 * them in a clickable element. Round the hit area to the card with an
 * `after:rounded-*` class.
 */
export function StretchedButton({ className, type = 'button', ...props }: StretchedButtonProps) {
  return (
    <button
      type={type}
      data-slot="stretched-button"
      className={cn(
        "cursor-pointer text-start outline-none after:absolute after:inset-0 after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-inset focus-visible:after:ring-ring",
        className,
      )}
      {...props}
    />
  );
}
