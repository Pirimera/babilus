import type { ComponentType, ReactElement, ReactNode } from 'react';
import { Toolbar, ToolbarLink } from '@ui-sdk/react/toolbar';
import { Plus } from 'lucide-react';
import { cn } from '@publikit/utils';
import { Button, buttonVariants } from '../../parts/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../../parts/dropdown-menu';
import { Tooltip, TooltipContent, TooltipTrigger } from '../../parts/tooltip';
import { useComponentLabels } from '../../labels/ui-labels-context';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface QuickActionsBarItem {
  id?: string;
  label: string;
  href?: string;
  icon: ComponentType<{ className?: string }>;
  highlighted?: boolean;
  disabled?: boolean;
  iconClassName?: string;
  itemClassName?: string;
}

export interface QuickActionsBarLinkArgs {
  action: QuickActionsBarItem;
  href?: string;
  className?: string;
  children: ReactNode;
  /** Name for the link; put it on the element as `aria-label` (desktop links are icon-only). */
  ariaLabel?: string;
}

/**
 * Returns the link element itself; it becomes the menu item or the toolbar link (arrow keys
 * move between the links, Tab leaves the bar).
 * `children` is plain content (icon, label): never wrap it in another control.
 */
export type QuickActionsBarLinkRenderer = (args: QuickActionsBarLinkArgs) => ReactElement;

export interface QuickActionsBarClassNames {
  root?: string;
  desktopList?: string;
  desktopButton?: string;
  desktopIcon?: string;
  tooltip?: string;
  mobileTrigger?: string;
  mobileTriggerIcon?: string;
  mobileContent?: string;
  mobileItem?: string;
  mobileItemIcon?: string;
  mobileItemLabel?: string;
}

export interface QuickActionsBarLabels {
  /** Name of the toolbar, and of the button that opens the same actions as a menu on mobile. */
  label?: string;
}

export interface QuickActionsBarProps {
  actions: QuickActionsBarItem[];
  renderLink: QuickActionsBarLinkRenderer;
  isMobile?: boolean;
  labels?: QuickActionsBarLabels;
  className?: string;
  classNames?: QuickActionsBarClassNames;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const PLACEHOLDER_HREF = '#';

function getActionKey(action: QuickActionsBarItem, index = 0): string {
  if (action.id) return action.id;
  if (action.href && action.href !== PLACEHOLDER_HREF) return action.href;
  if (action.label) return action.label;
  return `quick-action-${index}`;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function QuickActionsBar({
  actions,
  renderLink,
  isMobile = false,
  labels: labelsProp,
  className,
  classNames,
}: QuickActionsBarProps) {
  const labels = useComponentLabels('quickActionsBar', labelsProp);
  if (isMobile) {
    return (
      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <Button
              variant="ghost"
              size="icon"
              className={cn('h-8 w-8 text-primary hover:text-primary/80', classNames?.mobileTrigger)}
              aria-label={labels.label}
            >
              <Plus className={cn('h-4 w-4', classNames?.mobileTriggerIcon)} />
            </Button>
          }
        />
        <DropdownMenuContent
          align="center"
          className={cn(
            'w-56 bg-background/80 backdrop-blur-xl border border-border',
            classNames?.mobileContent
          )}
          data-slot="quick-actions-mobile-content"
        >
          {actions.map((action, index) => {
            const Icon = action.icon;
            const content = (
              <>
                <Icon className={cn('h-4 w-4', action.iconClassName, classNames?.mobileItemIcon)} />
                <span className={classNames?.mobileItemLabel}>{action.label}</span>
              </>
            );

            return (
              <DropdownMenuItem
                key={getActionKey(action, index)}
                disabled={action.disabled}
                className={classNames?.mobileItem}
                render={
                  renderLink({
                    action,
                    href: action.href,
                    ariaLabel: action.label,
                    className: cn(
                      'flex items-center gap-2 cursor-pointer',
                      action.highlighted && 'text-primary',
                      action.itemClassName
                    ),
                    children: content,
                  })
                }
              />
            );
          })}
        </DropdownMenuContent>
      </DropdownMenu>
    );
  }

  return (
    <Toolbar
      aria-label={labels.label}
      className={cn('flex items-center gap-1', classNames?.root, className)}
      data-slot="quick-actions-bar"
    >
      {actions.map((action, index) => {
        const Icon = action.icon;
        return (
          <Tooltip key={getActionKey(action, index)}>
            <TooltipTrigger
              render={
                <ToolbarLink
                  aria-disabled={action.disabled || undefined}
                  render={renderLink({
                    action,
                    href: action.href,
                    ariaLabel: action.label,
                    // The link itself is the icon button: no control nested inside it.
                    className: cn(
                      buttonVariants({ variant: 'ghost', size: 'icon' }),
                      'h-8 w-8',
                      action.highlighted && 'text-primary hover:text-primary/80',
                      action.disabled && 'pointer-events-none opacity-50',
                      action.itemClassName,
                      classNames?.desktopButton
                    ),
                    children: (
                      <Icon
                        className={cn('h-4 w-4', action.iconClassName, classNames?.desktopIcon)}
                        aria-hidden
                      />
                    ),
                  })}
                />
              }
            />
            <TooltipContent side="bottom" className={cn('text-xs', classNames?.tooltip)}>
              {action.label}
            </TooltipContent>
          </Tooltip>
        );
      })}
    </Toolbar>
  );
}
