import { createVirtualizer, type VirtualItem, type VirtualizerOptions } from "@ui-sdk/core";

export interface VirtualWindowState {
  count: number;
  estimate: (index: number) => number;
  key?: (index: number) => string;
  keep?: () => readonly number[];
  scrollMargin?: number;
}

export interface VirtualWindowSnapshot {
  items: VirtualItem[];
  size: number;
}

const EMPTY: VirtualWindowSnapshot = { items: [], size: 0 };

/**
 * A virtualizer whose count, estimates and scroll margin follow the latest
 * state. `items()` keeps its identity until the rows in view change, so the
 * snapshot is safe for `useSyncExternalStore`.
 */
export function createVirtualWindow(initial: VirtualWindowState, overscan: number) {
  let current = initial;
  const options: VirtualizerOptions = {
    count: () => current.count,
    estimate: (index) => current.estimate(index),
    overscan,
    key: (index) => current.key?.(index) ?? String(index),
    keep: () => current.keep?.() ?? [],
  };
  Object.defineProperty(options, "scrollMargin", { get: () => current.scrollMargin ?? 0 });
  const virtualizer = createVirtualizer(options);
  const listeners = new Set<() => void>();
  let snapshot: VirtualWindowSnapshot = { items: virtualizer.items(), size: virtualizer.size() };
  const sync = () => {
    const items = virtualizer.items();
    const size = virtualizer.size();
    if (items === snapshot.items && size === snapshot.size) return;
    snapshot = { items, size };
    for (const listener of [...listeners]) listener();
  };
  return {
    virtualizer,
    snapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener);
      const unsubscribe = virtualizer.subscribe(sync);
      return () => {
        listeners.delete(listener);
        unsubscribe();
      };
    },
    update(next: VirtualWindowState) {
      current = next;
      virtualizer.refresh();
      sync();
    },
  };
}

export const emptyVirtualWindow: () => VirtualWindowSnapshot = () => EMPTY;
