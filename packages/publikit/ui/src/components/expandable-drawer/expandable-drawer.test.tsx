import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render } from '@testing-library/react';
import { ExpandableDrawer } from './expandable-drawer';

afterEach(() => {
  cleanup();
});

function stubMatchMedia(matches: boolean) {
  vi.stubGlobal(
    'matchMedia',
    (query: string) =>
      ({
        matches,
        media: query,
        onchange: null,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        addListener: () => undefined,
        removeListener: () => undefined,
        dispatchEvent: () => false,
      }) as MediaQueryList,
  );
}

describe('ExpandableDrawer', () => {
  it('opens from the inline end without a top swipe handle on a mobile viewport', () => {
    stubMatchMedia(true);

    render(
      <ExpandableDrawer open onOpenChange={() => undefined} title="Settings" storageKey="test.drawer">
        <div>body</div>
      </ExpandableDrawer>,
    );

    const sheet = document.querySelector('[data-slot="drawer-content"]');
    expect(sheet?.getAttribute('data-side')).toBe('right');
    expect(sheet?.className).toContain('after:start-[calc(100%+var(--drawer-inset-end))]');
    expect(sheet?.className).not.toContain('after:start-full');
    expect(document.querySelector('[data-slot="drawer-grip"]')).toBeNull();
  });

  it('keeps the aside visible when expanded on a non-mobile viewport', () => {
    stubMatchMedia(false);

    render(
      <ExpandableDrawer
        open
        expanded
        onOpenChange={() => undefined}
        title="Settings"
        storageKey="test.drawer.split"
        aside={<div>aside-lists</div>}
      >
        <div>body</div>
      </ExpandableDrawer>,
    );

    const aside = document.querySelector('aside');
    expect(aside).not.toBeNull();
    expect(aside?.textContent).toContain('aside-lists');
    expect(aside?.className.split(/\s+/)).toContain('flex');
    expect(aside?.className.split(/\s+/)).not.toContain('hidden');
  });
});
