import type { ComponentType, ReactNode } from 'react';
import { Toolbar, ToolbarButton, ToolbarLink } from '@ui-sdk/react/toolbar';
import { cn } from '@publikit/utils';
import { buttonVariants } from '../../parts/button';

export interface ActionToolbarItem {
  id: string;
  label: string;
  icon: ComponentType<{ className?: string }>;
  onClick?: () => void;
  /** When set, renders as an external/internal link instead of a button. */
  href?: string;
  target?: string;
  rel?: string;
  variant?: 'default' | 'destructive';
  disabled?: boolean;
}

export interface ActionToolbarProps {
  items: ActionToolbarItem[];
  className?: string;
  /** Extra content after the action items (e.g. overflow). */
  trailing?: ReactNode;
}

/**
 * Icon+label action strip for detail panes. Placement (e.g. `sticky top-0` and spacing)
 * is the host's: pass it in `className`.
 */
export function ActionToolbar({ items, className, trailing }: ActionToolbarProps) {
  if (items.length === 0 && !trailing) return null;

  return (
    <Toolbar
      className={cn(
        'flex w-fit flex-row gap-0.5 rounded-2xl border border-border bg-background/60 p-1 backdrop-blur-xl',
        className,
      )}
      data-slot="action-toolbar"
    >
      {items.map((item) => {
        const Icon = item.icon;
        const destructive = item.variant === 'destructive';
        const itemClassName = cn(
          buttonVariants({ variant: 'ghost' }),
          'flex h-auto flex-col gap-1 px-2 py-1.5 data-[disabled]:pointer-events-none data-[disabled]:opacity-50',
          destructive ? 'hover:bg-destructive/10 hover:text-destructive' : 'hover:bg-background/80',
        );

        if (item.href) {
          return (
            <ToolbarLink
              key={item.id}
              href={item.disabled ? undefined : item.href}
              target={item.target}
              rel={item.rel}
              aria-disabled={item.disabled || undefined}
              className={cn(itemClassName, item.disabled && 'pointer-events-none opacity-50')}
            >
              <Icon className="size-4" aria-hidden />
              <span className="text-[10px] leading-none">{item.label}</span>
            </ToolbarLink>
          );
        }

        return (
          <ToolbarButton
            key={item.id}
            className={itemClassName}
            disabled={item.disabled || !item.onClick}
            onClick={item.onClick}
          >
            <Icon className="size-4" aria-hidden />
            <span className="text-[10px] leading-none">{item.label}</span>
          </ToolbarButton>
        );
      })}
      {trailing}
    </Toolbar>
  );
}
