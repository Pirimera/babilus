/**
 * Item-list rules shared by navigation surfaces (rail, bottom bar): which items
 * show, what badge they carry, and which ones fit before the overflow list.
 */

/** A count, a `'dot'` (activity without a number), or `null` to hide. */
export type NavBadge = number | 'dot' | null;

/** Fields the list helpers read. Navigation item types satisfy it structurally. */
export interface NavListItem {
  id: string;
  /** Badge (`null` / omitted to hide) */
  badge?: NavBadge;
  /** Default true. */
  visible?: boolean;
  /** Keeps the item displayed when the list overflows. */
  pinned?: boolean;
}

export interface DeriveNavListsOptions {
  /**
   * Pinned items also respect `maxDisplayedItems`: the earliest pinned items
   * fill the slots and later ones overflow. For surfaces with a hard width
   * (a bottom bar). Default false: every pinned item stays displayed.
   */
  capPinned?: boolean;
}

export function isNavItemVisible(item: Pick<NavListItem, 'visible'>): boolean {
  return item.visible !== false;
}

/** `getItemBadge` wins over `item.badge` when provided. */
export function resolveNavItemBadge<T extends NavListItem>(
  item: T,
  getItemBadge?: (item: T) => NavBadge,
): NavBadge {
  if (getItemBadge) return getItemBadge(item);
  return item.badge ?? null;
}

/**
 * Split ordered `items` into the displayed list and the overflow "more" list.
 *
 * Walks visible items in list order. Every pinned item stays displayed; the
 * remaining slots (up to `maxDisplayedItems`) fill with unpinned items in that
 * same order. When pinned items alone exceed the cap, every pinned item stays
 * and nothing else is displayed — unless `capPinned`, which keeps only the
 * earliest pinned items up to the cap.
 */
export function deriveNavLists<T extends NavListItem>(
  items: readonly T[],
  maxDisplayedItems: number,
  options?: DeriveNavListsOptions,
): { displayedItems: T[]; moreItems: T[] } {
  const visible = items.filter(isNavItemVisible);
  const pinned = visible.filter((item) => item.pinned === true);

  let displayedItems: T[];
  if (pinned.length >= maxDisplayedItems) {
    displayedItems = options?.capPinned ? pinned.slice(0, Math.max(0, maxDisplayedItems)) : pinned;
  } else {
    const unpinnedSlots = maxDisplayedItems - pinned.length;
    displayedItems = [];
    let unpinnedTaken = 0;

    for (const item of visible) {
      if (item.pinned === true) {
        displayedItems.push(item);
        continue;
      }
      if (unpinnedTaken < unpinnedSlots) {
        displayedItems.push(item);
        unpinnedTaken += 1;
      }
    }
  }

  const displayedIds = new Set(displayedItems.map((item) => item.id));
  const moreItems = visible.filter((item) => !displayedIds.has(item.id));

  return { displayedItems, moreItems };
}
