import type { ReactElement, ReactNode } from 'react';

/** What a routing adapter's `renderLink` receives: spread it onto the router's link. */
export interface NavLinkRenderProps {
  href: string;
  /** Match `href` exactly (the root `/` only), so Home is not active on every page. */
  end: boolean;
  /** Final classes, already resolved for the active state. */
  className: string;
  'aria-current'?: 'page';
  'data-active': boolean;
  'data-slot': string;
  onClick?: () => void;
  children: ReactNode;
}

/**
 * Connects navigation items to any router without importing it.
 *
 * - `isActive(href, { end })` says whether `href` is the current page. It is
 *   called during render: a plain function (close over the current location),
 *   never a hook.
 * - `renderLink` renders a real link (router `Link`, `<a>`). The item resolves its
 *   active classes and `aria-current` itself, so any link component works.
 * - Without `renderLink`, the item is a button that calls `onNavigate(href)`.
 */
export interface RoutingAdapter {
  isActive?: (href: string, options: { end: boolean }) => boolean;
  renderLink?: (props: NavLinkRenderProps) => ReactElement;
  onNavigate?: (href: string) => void;
}

/** Root hrefs match exactly; every other href also matches its nested routes. */
export function navHrefEnd(href: string): boolean {
  return href === '/' || href === '';
}

export function resolveNavActive(href: string, routingAdapter?: RoutingAdapter): boolean {
  return routingAdapter?.isActive?.(href, { end: navHrefEnd(href) }) ?? false;
}
