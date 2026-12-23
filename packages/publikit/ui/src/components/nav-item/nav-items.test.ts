import { describe, expect, it } from 'vitest';
import { deriveNavLists, isNavItemVisible, resolveNavItemBadge, type NavListItem } from './index';

function item(overrides: Partial<NavListItem> & Pick<NavListItem, 'id'>): NavListItem {
  return { visible: true, pinned: false, ...overrides };
}

describe('deriveNavLists', () => {
  it('keeps list order and fills unpinned slots around pinned items', () => {
    const items = [
      item({ id: 'a' }),
      item({ id: 'b', pinned: true }),
      item({ id: 'c' }),
      item({ id: 'd', visible: false }),
      item({ id: 'e' }),
    ];

    const { displayedItems, moreItems } = deriveNavLists(items, 3);

    // pinned B stays; unpinned slots take A then C in list order (not B first)
    expect(displayedItems.map(({ id }) => id)).toEqual(['a', 'b', 'c']);
    expect(moreItems.map(({ id }) => id)).toEqual(['e']);
  });

  it('keeps every pinned item when they alone exceed the cap', () => {
    const items = [
      item({ id: 'a' }),
      item({ id: 'b', pinned: true }),
      item({ id: 'c', pinned: true }),
      item({ id: 'd', pinned: true }),
      item({ id: 'e' }),
    ];

    const { displayedItems, moreItems } = deriveNavLists(items, 2);

    expect(displayedItems.map(({ id }) => id)).toEqual(['b', 'c', 'd']);
    expect(moreItems.map(({ id }) => id)).toEqual(['a', 'e']);
  });

  it('caps pinned items too with capPinned, keeping the earliest ones', () => {
    const items = [
      item({ id: 'a' }),
      item({ id: 'b', pinned: true }),
      item({ id: 'c', pinned: true }),
      item({ id: 'd', pinned: true }),
      item({ id: 'e' }),
    ];

    const { displayedItems, moreItems } = deriveNavLists(items, 2, { capPinned: true });

    expect(displayedItems.map(({ id }) => id)).toEqual(['b', 'c']);
    expect(moreItems.map(({ id }) => id)).toEqual(['a', 'd', 'e']);
  });
});

describe('isNavItemVisible', () => {
  it('treats a missing flag as visible', () => {
    expect(isNavItemVisible({})).toBe(true);
    expect(isNavItemVisible({ visible: false })).toBe(false);
  });
});

describe('resolveNavItemBadge', () => {
  it('prefers getItemBadge over item.badge', () => {
    const mail = item({ id: 'mail', badge: 2 });
    expect(resolveNavItemBadge(mail, () => 9)).toBe(9);
    expect(resolveNavItemBadge(mail)).toBe(2);
    expect(resolveNavItemBadge(item({ id: 'x' }))).toBeNull();
    expect(resolveNavItemBadge(item({ id: 'dot', badge: 'dot' }))).toBe('dot');
  });
});
