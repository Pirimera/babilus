import { beforeEach, vi } from 'vitest';

beforeEach(() => {
  class ResizeObserverMock {
    observe = vi.fn();
    disconnect = vi.fn();
    unobserve = vi.fn();
  }

  globalThis.ResizeObserver = ResizeObserverMock as unknown as typeof ResizeObserver;
});
