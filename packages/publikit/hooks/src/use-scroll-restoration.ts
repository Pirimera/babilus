import { useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import { debounce } from '@publikit/utils';

import { getScrollPosition, setScrollPosition, type ScrollAxis } from './scroll-axis';

const SAVE_DEBOUNCE_MS = 150;

export interface ScrollStorageAdapter {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export interface UseScrollRestorationOptions {
  /** Key the position is stored under. */
  storageKey: string;
  /** Axis to save and restore. Default `y`. */
  axis?: ScrollAxis;
  /** Where the position is kept. Default `sessionStorage`. */
  storage?: ScrollStorageAdapter;
}

function readPosition(storage: ScrollStorageAdapter, key: string): number | null {
  try {
    const position = Number.parseInt(storage.getItem(key) ?? '', 10);
    return Number.isFinite(position) && position > 0 ? position : null;
  } catch {
    // Storage can be blocked (private mode, sandboxed frame).
    return null;
  }
}

function writePosition(storage: ScrollStorageAdapter, key: string, position: number): void {
  try {
    storage.setItem(key, String(Math.round(position)));
  } catch {
    // Storage can be blocked or full; the position is then simply not kept.
  }
}

/**
 * Remembers how far a scroll container was scrolled and puts it back there
 * when it mounts again.
 *
 * The position is saved as the container scrolls, and once more on unmount.
 * Only a scroll saves: a container whose content has not loaded yet cannot
 * reach the saved position, and keeps it stored for later.
 */
export function useScrollRestoration(
  element: HTMLElement | null,
  { storageKey, axis = 'y', storage }: UseScrollRestorationOptions,
): void {
  const store = useMemo(
    () => storage ?? (typeof sessionStorage === 'undefined' ? null : sessionStorage),
    [storage],
  );

  // Where restoring left the container, until the scroll event it caused arrives.
  const restoredPositionRef = useRef<number | null>(null);

  // Before paint, so the container never shows at the top first.
  useLayoutEffect(() => {
    if (!element || !store) return;
    const saved = readPosition(store, storageKey);
    if (saved === null) return;

    const before = getScrollPosition(element, axis);
    setScrollPosition(element, axis, saved);
    const reached = getScrollPosition(element, axis);
    restoredPositionRef.current = reached === before ? null : reached;
  }, [element, store, storageKey, axis]);

  useEffect(() => {
    if (!element || !store) return;

    const save = debounce(
      (position: number) => writePosition(store, storageKey, position),
      SAVE_DEBOUNCE_MS,
    );
    const handleScroll = () => {
      const position = getScrollPosition(element, axis);
      const restored = restoredPositionRef.current;
      restoredPositionRef.current = null;
      // Restoring scrolls too. That event must not save: short content stops
      // the container before the saved position, which would overwrite it.
      if (position === restored) return;
      save(position);
    };

    element.addEventListener('scroll', handleScroll, { passive: true });
    return () => {
      element.removeEventListener('scroll', handleScroll);
      // Write a position still waiting on the debounce before it is dropped.
      save.flush();
    };
  }, [element, store, storageKey, axis]);
}
