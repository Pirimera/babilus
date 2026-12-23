import { memo, type ComponentType } from 'react';
import { cn } from '@publikit/utils';
import { Badge } from '../badge';
import type { NavBadge } from './nav-items';
import { navHrefEnd, resolveNavActive, type RoutingAdapter } from './routing-adapter';
import { useUiLabels } from '../../labels/ui-labels-context';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface NavItemData {
  name: string;
  href: string;
  icon: ComponentType<{ className?: string }>;
  /** Shown instead of `icon` while the item is active (e.g. a filled variant). */
  activeIcon?: ComponentType<{ className?: string }>;
}

export interface NavItemClassNames {
  item?: string;
  itemActive?: string;
  itemInactive?: string;
  itemIconWrapper?: string;
  itemIcon?: string;
  itemLabel?: string;
  itemBadge?: string;
  /** The `'dot'` badge (position, size, colour). */
  itemBadgeDot?: string;
  /** Applied when `scrollable` is true (bottom navigation scroll list). */
  scrollItem?: string;
}

export interface NavItemProps {
  item: NavItemData;
  /** Resolved badge: a count, `'dot'`, or null to hide */
  badge: NavBadge;
  routingAdapter?: RoutingAdapter;
  onClick?: () => void;
  classNames?: NavItemClassNames;
  /** When true, merges `scrollItem` into the item root class list */
  scrollable?: boolean;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function resolveRootClassNames(
  classNames: NavItemClassNames | undefined,
  isActive: boolean,
  scrollable: boolean,
): string {
  return cn(
    classNames?.item,
    scrollable && classNames?.scrollItem,
    isActive ? classNames?.itemActive : classNames?.itemInactive,
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/**
 * Shared navigation item for rail and bottom bar layouts.
 *
 * Renders accessible markup with token-driven className slots. Active state comes
 * from the routing adapter's `isActive`; with `renderLink` the item is the host's
 * link, otherwise a button with the same slots that calls `onNavigate`.
 */
function NavItemInner({
  item,
  badge,
  routingAdapter,
  onClick,
  classNames,
  scrollable = false,
}: NavItemProps) {
  const isActive = resolveNavActive(item.href, routingAdapter);
  const Icon = isActive && item.activeIcon ? item.activeIcon : item.icon;
  const { navBadgeDot } = useUiLabels();

  // DOM order is visual order (icon, then label), whatever classes the host passes.
  // The badge anchors to the icon itself (inner relative), not the padded chrome
  // wrapper — otherwise `p-2` on `itemIconWrapper` pushes count badges off-corner.
  // Assistive tech skips the badge; the label carries the count so the name reads
  // "Inbox 4", not "4 Inbox".
  const content = (
    <>
      <span className={classNames?.itemIconWrapper}>
        <span className="relative inline-flex shrink-0" data-slot="item-icon">
          <Icon className={classNames?.itemIcon} />
          {badge === 'dot' ? (
            <span
              className={cn('block size-2 rounded-full bg-badge', classNames?.itemBadgeDot)}
              data-slot="item-badge"
              data-variant="dot"
              aria-hidden
            />
          ) : (
            <Badge
              value={badge}
              variant="count"
              size="sm"
              className={classNames?.itemBadge}
              data-slot="item-badge"
              aria-hidden
            />
          )}
        </span>
      </span>
      {/* `dir="auto"`: a name in another script truncates at its own end, not mid-word. */}
      <span className={classNames?.itemLabel} dir="auto">
        {item.name}
        {badge ? <> <span className="sr-only">{badge === 'dot' ? navBadgeDot : badge}</span></> : null}
      </span>
    </>
  );

  const className = resolveRootClassNames(classNames, isActive, scrollable);

  if (routingAdapter?.renderLink) {
    return routingAdapter.renderLink({
      href: item.href,
      end: navHrefEnd(item.href),
      className,
      'aria-current': isActive ? 'page' : undefined,
      'data-active': isActive,
      'data-slot': 'item',
      onClick,
      children: content,
    });
  }

  return (
    <button
      type="button"
      onClick={() => {
        onClick?.();
        routingAdapter?.onNavigate?.(item.href);
      }}
      aria-current={isActive ? 'page' : undefined}
      data-active={isActive}
      data-slot="item"
      className={className}
    >
      {content}
    </button>
  );
}

NavItemInner.displayName = 'NavItem';

export const NavItem = memo(NavItemInner);
