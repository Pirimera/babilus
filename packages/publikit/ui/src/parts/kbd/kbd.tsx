import * as React from 'react';
import { Fragment } from 'react';

import { cn } from '@publikit/utils';

function Kbd({ className, ...props }: KbdProps) {
  return (
    <kbd
      data-slot="kbd"
      className={cn(
        "pointer-events-none inline-flex h-5 w-fit min-w-5 items-center justify-center gap-1 rounded-sm bg-muted px-1 font-sans text-xs font-medium text-muted-foreground select-none in-data-[slot=tooltip-content]:bg-background/20 in-data-[slot=tooltip-content]:text-background dark:in-data-[slot=tooltip-content]:bg-background/10 [&_svg:not([class*='size-'])]:size-3",
        className,
      )}
      {...props}
    />
  );
}

function KbdGroup({ className, ...props }: KbdGroupProps) {
  return (
    <div
      data-slot="kbd-group"
      className={cn('inline-flex items-center gap-1', className)}
      {...props}
    />
  );
}

export type KbdProps = React.ComponentProps<'kbd'>;
export type KbdGroupProps = React.ComponentProps<'div'>;

export interface ShortcutKeysProps {
  /** Individual keycaps. Multiple keys are a chord unless `alt` is set. */
  keys: readonly string[];
  /** When true, render keys as alternatives with a `/` separator (e.g. j / k). */
  alt?: boolean;
  className?: string;
}

/** Renders one or more `Kbd` keycaps, optionally grouped. Shared across apps. */
function ShortcutKeys({ keys, alt = false, className }: ShortcutKeysProps) {
  if (keys.length === 0) return null;

  if (keys.length === 1) {
    return <Kbd className={className}>{keys[0]}</Kbd>;
  }

  return (
    <KbdGroup className={className}>
      {keys.map((key, index) => (
        <Fragment key={`${key}-${index}`}>
          {index > 0 ? (
            alt ? (
              <span className="text-xs text-muted-foreground">/</span>
            ) : (
              // Chord keys sit side by side; screen readers hear "Ctrl + K".
              <span className="sr-only">+</span>
            )
          ) : null}
          <Kbd>{key}</Kbd>
        </Fragment>
      ))}
    </KbdGroup>
  );
}

export { Kbd, KbdGroup, ShortcutKeys };
