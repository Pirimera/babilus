import { useMemo, type ReactNode } from 'react';
import { Toolbar, ToolbarButton } from '@ui-sdk/react/toolbar';
import { MoreVertical, type LucideIcon } from 'lucide-react';
import { cn } from '@publikit/utils';
import { buttonVariants } from '../../parts/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../../parts/dropdown-menu';
import { Tooltip, TooltipContent, TooltipTrigger } from '../../parts/tooltip';
import { useComponentLabels } from '../../labels/ui-labels-context';

export interface ItemAction<T = unknown> {
  /** Unique identifier for the action */
  id: string;
  /** Display label for the action */
  label: string;
  /** Icon to display (Lucide icon component) */
  icon?: LucideIcon;
  /** Custom icon element (alternative to icon prop) */
  iconElement?: ReactNode;
  /** Action handler - receives the item */
  onAction: (item: T) => void;
  /** Whether to show this action - can be a boolean or a function that evaluates per item */
  visible?: boolean | ((item: T) => boolean);
  /** Whether the action is disabled */
  disabled?: boolean | ((item: T) => boolean);
  /** Variant for styling (e.g., destructive for delete) */
  variant?: 'default' | 'destructive';
  /** Optional keyboard shortcut hint */
  shortcut?: string;
  /** Whether this is a toggle action (shows active state) */
  isToggle?: boolean;
  /** For toggle actions, whether it's currently active */
  isActive?: boolean | ((item: T) => boolean);
}

/** How the actions are shown. Hosts that render `ItemActions` for a caller pass these through. */
export interface ItemActionsOptions {
  /** `inline` shows buttons, `dropdown` a menu, `both` the first `maxInlineActions` inline and the rest in a menu. */
  displayMode?: 'inline' | 'dropdown' | 'both';
  /** In `both` mode, how many actions stay inline. Default 4. */
  maxInlineActions?: number;
  /** Hide the actions until the host (`group`) is hovered or they hold focus. Default true. */
  showOnHover?: boolean;
  /** Size of the action buttons. */
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

export interface ItemActionsProps<T = unknown> extends ItemActionsOptions {
  /** The item data to pass to action handlers */
  item: T;
  /** Array of actions to display */
  actions: ItemAction<T>[];
  labels?: ItemActionsLabels;
}

export interface ItemActionsLabels {
  /** Accessible name of the toolbar. */
  toolbar?: string;
  /** Accessible name of the overflow menu button. */
  more?: string;
}

/**
 * Evaluates a value that can be a boolean or a function
 */
function evaluateCondition<T>(
  condition: boolean | ((item: T) => boolean) | undefined,
  item: T,
  defaultValue: boolean
): boolean {
  if (condition === undefined) return defaultValue;
  if (typeof condition === 'function') return condition(item);
  return condition;
}

/**
 * ItemActions - Renders action buttons/menu for item cards
 *
 * A toolbar: one tab stop per item, arrow keys between its actions.
 *
 * Sits above a host's stretched link (`relative z-10`). Never place it inside a
 * clickable element: the host activates through a title `<button>` whose
 * `after:absolute after:inset-0` pseudo-element covers the card.
 * 
 * Supports multiple display modes:
 * - 'inline': Shows all actions as icon buttons
 * - 'dropdown': Shows all actions in a dropdown menu
 * - 'both': Shows primary actions inline, overflow in dropdown
 * 
 * @example
 * ```tsx
 * <ItemActions
 *   item={contentItem}
 *   actions={[
 *     { id: 'delete', label: 'Delete', icon: Trash2, onAction: handleDelete, variant: 'destructive' },
 *     { id: 'duplicate', label: 'Duplicate', icon: Copy, onAction: handleDuplicate },
 *     { id: 'share', label: 'Share', icon: Share, onAction: handleShare },
 *   ]}
 *   displayMode="inline"
 *   showOnHover
 * />
 * ```
 */
export function ItemActions<T>({
  item,
  actions,
  displayMode = 'inline',
  maxInlineActions = 4,
  showOnHover = true,
  size = 'sm',
  className,
  labels: labelsProp,
}: ItemActionsProps<T>) {
  const labels = useComponentLabels('itemActions', labelsProp);

  // Filter visible actions
  const visibleActions = useMemo(() => {
    return actions.filter((action) =>
      evaluateCondition(action.visible, item, true)
    );
  }, [actions, item]);

  // Split actions for 'both' mode
  const { inlineActions, dropdownActions } = useMemo(() => {
    if (displayMode === 'dropdown') {
      return { inlineActions: [], dropdownActions: visibleActions };
    }
    if (displayMode === 'inline') {
      return { inlineActions: visibleActions, dropdownActions: [] };
    }
    // 'both' mode - split based on maxInlineActions
    return {
      inlineActions: visibleActions.slice(0, maxInlineActions),
      dropdownActions: visibleActions.slice(maxInlineActions),
    };
  }, [displayMode, visibleActions, maxInlineActions]);

  // Group destructive actions separately in dropdown
  const { normalDropdownActions, destructiveDropdownActions } = useMemo(() => {
    const normal = dropdownActions.filter((a) => a.variant !== 'destructive');
    const destructive = dropdownActions.filter((a) => a.variant === 'destructive');
    return { normalDropdownActions: normal, destructiveDropdownActions: destructive };
  }, [dropdownActions]);

  const buttonSizeClass = {
    sm: 'h-7 w-7',
    md: 'h-8 w-8',
    lg: 'h-9 w-9',
  }[size];

  const iconSizeClass = {
    sm: 'h-3.5 w-3.5',
    md: 'h-4 w-4',
    lg: 'h-5 w-5',
  }[size];

  if (visibleActions.length === 0) {
    return null;
  }

  const runAction = (action: ItemAction<T>) => {
    if (!evaluateCondition(action.disabled, item, false)) {
      action.onAction(item);
    }
  };

  const renderInlineAction = (action: ItemAction<T>) => {
    const isDisabled = evaluateCondition(action.disabled, item, false);
    const isActive = action.isToggle && evaluateCondition(action.isActive, item, false);
    const Icon = action.icon;

    return (
      <Tooltip key={action.id}>
        <TooltipTrigger
          render={
            <ToolbarButton
              className={cn(
                buttonVariants({ variant: 'ghost', size: 'icon' }),
                buttonSizeClass,
                'data-[disabled]:pointer-events-none data-[disabled]:opacity-50',
                action.variant === 'destructive' && 'text-destructive hover:text-destructive hover:bg-destructive/10',
                isActive && 'text-primary hover:text-primary'
              )}
              disabled={isDisabled}
              aria-label={action.label}
              aria-pressed={action.isToggle ? isActive : undefined}
              onClick={() => runAction(action)}
            >
              {action.iconElement || (Icon && (
                <Icon className={cn(iconSizeClass, isActive && 'fill-current')} />
              ))}
            </ToolbarButton>
          }
        />
        <TooltipContent side="bottom">
          <p>{action.label}</p>
          {action.shortcut && (
            <span className="ms-2 text-xs text-muted-foreground">
              {action.shortcut}
            </span>
          )}
        </TooltipContent>
      </Tooltip>
    );
  };

  const renderDropdownAction = (action: ItemAction<T>) => {
    const isDisabled = evaluateCondition(action.disabled, item, false);
    const isActive = action.isToggle && evaluateCondition(action.isActive, item, false);
    const Icon = action.icon;

    return (
      <DropdownMenuItem
        key={action.id}
        disabled={isDisabled}
        className={cn(
          action.variant === 'destructive' && 'text-destructive focus:text-destructive',
          isActive && 'text-primary'
        )}
        onSelect={() => runAction(action)}
      >
        {action.iconElement || (Icon && (
          <Icon className={cn('me-2', iconSizeClass, isActive && 'fill-current')} />
        ))}
        {action.label}
        {action.shortcut && (
          <span className="ms-auto text-xs text-muted-foreground">
            {action.shortcut}
          </span>
        )}
      </DropdownMenuItem>
    );
  };

  return (
    <Toolbar
      aria-label={labels.toolbar}
      data-slot="item-actions"
      className={cn(
        'relative z-10 flex items-center gap-0.5',
        showOnHover &&
          'opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 has-[[data-open]]:opacity-100',
        className
      )}
    >
      {/* Inline actions */}
      {inlineActions.map(renderInlineAction)}

      {/* Dropdown for overflow actions */}
      {dropdownActions.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <ToolbarButton
                className={cn(buttonVariants({ variant: 'ghost', size: 'icon' }), buttonSizeClass)}
                aria-label={labels.more}
              >
                <MoreVertical className={iconSizeClass} />
              </ToolbarButton>
            }
          />
          <DropdownMenuContent align="end" className="min-w-[160px]">
            {normalDropdownActions.map(renderDropdownAction)}
            {destructiveDropdownActions.length > 0 && normalDropdownActions.length > 0 && (
              <DropdownMenuSeparator />
            )}
            {destructiveDropdownActions.map(renderDropdownAction)}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </Toolbar>
  );
}

