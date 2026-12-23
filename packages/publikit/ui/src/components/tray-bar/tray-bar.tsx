import { memo, useMemo, type ComponentType, type ReactNode } from 'react';
import { ChevronLeft, ChevronRight, SquareArrowOutUpRight, Trash2, X } from 'lucide-react';
import { cn } from '@publikit/utils';
import { Badge } from '../badge';
import { Button } from '../../parts/button';
import { resolveTrayBarClassNames } from './tray-bar-defaults';
import { useComponentLabels } from '../../labels/ui-labels-context';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/** Represents an item in the minimizable tray. */
export type TrayBarItem = {
  id: string;
  title: string;
  status?: 'idle' | 'busy';
  payload?: unknown;
};

export type TrayBarIcon = ComponentType<{ className?: string }>;

/** Logical corners: `start` / `end` follow the reading direction. */
export type TrayBarPosition =
  | 'bottom-start'
  | 'bottom-end'
  | 'bottom-center'
  | 'top-start'
  | 'top-end'
  | 'top-center';

/** Labels for tray actions (pass translated strings). */
export type TrayBarLabels = {
  unpinAll?: string;
  open?: string;
  removeFromTray?: string;
  collapseTray?: string;
  expandTray?: string;
  busy?: string;
};

/** Optional feature flags. Defaults keep behaviour enabled. */
export type TrayBarFeatures = {
  countBadge?: boolean;
  statusIndicator?: boolean;
  maxVisibleItems?: number;
  /** Default: true (`bottom-20`, `md:bottom-4`). */
  clearBottomNavigation?: boolean;
};

/** Class name overrides for every visual slot of TrayBar. */
export type TrayBarClassNames = {
  root?: string;
  panel?: string;
  panelOpen?: string;
  panelClosed?: string;
  itemList?: string;
  item?: string;
  itemTitle?: string;
  itemBusyIndicator?: string;
  itemRestoreButton?: string;
  itemRestoreIcon?: string;
  itemRemoveButton?: string;
  itemRemoveIcon?: string;
  clearButton?: string;
  clearIcon?: string;
  toggleWrapper?: string;
  toggleButton?: string;
  toggleIcon?: string;
  countBadge?: string;
};

/** Icon slot overrides. */
export type TrayBarSlots = {
  collapseIcon?: TrayBarIcon;
  expandIcon?: TrayBarIcon;
  clearIcon?: TrayBarIcon;
  restoreIcon?: TrayBarIcon;
  removeIcon?: TrayBarIcon;
};

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export interface TrayBarProps {
  items: TrayBarItem[];
  isOpen: boolean;
  onToggleOpen: () => void;
  onRestore: (id: string) => void;
  onRemove: (id: string) => void;
  onClear: () => void;
  position?: TrayBarPosition;
  labels?: TrayBarLabels;
  features?: TrayBarFeatures;
  classNames?: TrayBarClassNames;
  slots?: TrayBarSlots;
  renderItemTitle?: (item: TrayBarItem) => ReactNode;
}

function TrayBarInner({
  items,
  isOpen,
  onToggleOpen,
  onRestore,
  onRemove,
  onClear,
  position = 'bottom-end',
  labels: labelsProp,
  features,
  classNames,
  slots,
  renderItemTitle,
}: TrayBarProps) {
  const labels = useComponentLabels('trayBar', labelsProp);
  const showCountBadge = features?.countBadge !== false;
  const showStatusIndicator = features?.statusIndicator !== false;
  const maxVisibleItems = features?.maxVisibleItems;
  const resolvedClassNames = useMemo(
    () =>
      resolveTrayBarClassNames(classNames, {
        clearBottomNavigation: features?.clearBottomNavigation,
      }),
    [classNames, features?.clearBottomNavigation],
  );


  const visibleItems = useMemo(
    () => (maxVisibleItems ? items.slice(0, maxVisibleItems) : items),
    [items, maxVisibleItems],
  );

  // The panel collapses toward the edge it sits on (centre collapses toward `end`).
  // Defaults are drawn for LTR; `toggleIcon` mirrors them in RTL.
  const collapsesToStart = position.endsWith('-start');
  const CollapseIcon = slots?.collapseIcon ?? (collapsesToStart ? ChevronLeft : ChevronRight);
  const ExpandIcon = slots?.expandIcon ?? (collapsesToStart ? ChevronRight : ChevronLeft);
  const ClearIcon = slots?.clearIcon ?? Trash2;
  const RestoreIcon = slots?.restoreIcon ?? SquareArrowOutUpRight;
  const RemoveIcon = slots?.removeIcon ?? X;
  const ToggleIcon = isOpen ? CollapseIcon : ExpandIcon;

  if (!items.length) {
    return null;
  }

  return (
    <div
      className={resolvedClassNames.root}
      data-slot="tray-bar"
      data-position={position}
      data-open={isOpen}
    >
      <div
        className={cn(
          resolvedClassNames.panel,
          isOpen ? resolvedClassNames.panelOpen : resolvedClassNames.panelClosed,
        )}
        data-slot="tray-panel"
        data-open={isOpen}
      >
        {isOpen && (
          <>
            <div className={resolvedClassNames.itemList} data-slot="tray-item-list">
              {visibleItems.map((item) => (
                <div
                  key={item.id}
                  className={resolvedClassNames.item}
                  data-slot="tray-item"
                  data-status={item.status ?? 'idle'}
                >
                  {showStatusIndicator && item.status === 'busy' ? (
                    <span
                      className={resolvedClassNames.itemBusyIndicator}
                      data-slot="tray-item-busy"
                      role="img"
                      aria-label={labels.busy}
                    />
                  ) : null}
                  <span className={resolvedClassNames.itemTitle} data-slot="tray-item-title">
                    {renderItemTitle ? renderItemTitle(item) : item.title}
                  </span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    onClick={() => onRestore(item.id)}
                    aria-label={labels.open}
                    className={resolvedClassNames.itemRestoreButton}
                    data-action="restore"
                  >
                    <RestoreIcon className={resolvedClassNames.itemRestoreIcon} />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    onClick={() => onRemove(item.id)}
                    aria-label={labels.removeFromTray}
                    className={resolvedClassNames.itemRemoveButton}
                    data-action="remove"
                  >
                    <RemoveIcon className={resolvedClassNames.itemRemoveIcon} />
                  </Button>
                </div>
              ))}
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={onClear}
              aria-label={labels.unpinAll}
              className={resolvedClassNames.clearButton}
            >
              <ClearIcon className={resolvedClassNames.clearIcon} />
            </Button>
          </>
        )}

        <div className={resolvedClassNames.toggleWrapper} data-slot="tray-toggle-wrapper">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={onToggleOpen}
            aria-label={isOpen ? labels.collapseTray : labels.expandTray}
            aria-expanded={isOpen}
            className={resolvedClassNames.toggleButton}
            data-open={isOpen}
          >
            <ToggleIcon className={resolvedClassNames.toggleIcon} />
          </Button>
          {!isOpen && showCountBadge && (
            <Badge
              value={items.length}
              variant="count"
              size="sm"
              className={resolvedClassNames.countBadge}
              data-slot="tray-count-badge"
            />
          )}
        </div>
      </div>
    </div>
  );
}

TrayBarInner.displayName = 'TrayBar';

export const TrayBar = memo(TrayBarInner);
