import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { useIntersectionLoadMore } from '../src/use-intersection-load-more';

let lastObserverCallback: (entries: IntersectionObserverEntry[]) => void;
let lastObserverOptions: IntersectionObserverInit | undefined;
let observerCount = 0;
const mockObserve = vi.fn();
const mockDisconnect = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  observerCount = 0;

  global.IntersectionObserver = class MockIntersectionObserver {
    constructor(
      callback: IntersectionObserverCallback,
      options?: IntersectionObserverInit
    ) {
      lastObserverCallback = callback as (entries: IntersectionObserverEntry[]) => void;
      lastObserverOptions = options;
      observerCount += 1;
    }
    observe = mockObserve;
    disconnect = mockDisconnect;
    unobserve = vi.fn();
    takeRecords() {
      return [];
    }
  } as unknown as typeof IntersectionObserver;
});

describe('useIntersectionLoadMore', () => {
  it('calls onLoadMore when intersecting', () => {
    const onLoadMore = vi.fn();
    const { result } = renderHook(() =>
      useIntersectionLoadMore({
        onLoadMore,
        hasNextPage: true,
        isFetchingNextPage: false,
      })
    );

    act(() => result.current.sentinelRef(document.createElement('div')));

    lastObserverCallback([{ isIntersecting: true } as IntersectionObserverEntry]);
    expect(onLoadMore).toHaveBeenCalledTimes(1);
  });

  it('ignores empty observer entries', () => {
    const onLoadMore = vi.fn();
    const { result } = renderHook(() =>
      useIntersectionLoadMore({
        onLoadMore,
        hasNextPage: true,
        isFetchingNextPage: false,
      })
    );

    act(() => result.current.sentinelRef(document.createElement('div')));
    lastObserverCallback([]);
    expect(onLoadMore).not.toHaveBeenCalled();
  });

  it('uses custom rootMargin and threshold', () => {
    const onLoadMore = vi.fn();
    const { result } = renderHook(() =>
      useIntersectionLoadMore({
        onLoadMore,
        hasNextPage: true,
        isFetchingNextPage: false,
        rootMargin: '400px',
        threshold: 0.5,
      })
    );

    act(() => result.current.sentinelRef(document.createElement('div')));

    expect(lastObserverOptions?.rootMargin).toBe('400px');
    expect(lastObserverOptions?.threshold).toBe(0.5);
  });

  it('does not observe when disabled, out of pages, or already fetching', () => {
    const cases = [
      { enabled: false, hasNextPage: true, isFetchingNextPage: false },
      { enabled: true, hasNextPage: false, isFetchingNextPage: false },
      { enabled: true, hasNextPage: true, isFetchingNextPage: true },
    ];

    for (const options of cases) {
      const { result, unmount } = renderHook(() =>
        useIntersectionLoadMore({ onLoadMore: vi.fn(), ...options }),
      );

      act(() => result.current.sentinelRef(document.createElement('div')));
      expect(observerCount).toBe(0);
      unmount();
    }
  });

  it('keeps one observer when the callback changes identity', () => {
    const calls: string[] = [];
    const { result, rerender } = renderHook(
      ({ name }: { name: string }) =>
        useIntersectionLoadMore({
          onLoadMore: () => calls.push(name),
          hasNextPage: true,
          isFetchingNextPage: false,
        }),
      { initialProps: { name: 'first' } },
    );
    act(() => result.current.sentinelRef(document.createElement('div')));
    rerender({ name: 'second' });

    expect(observerCount).toBe(1);

    lastObserverCallback([{ isIntersecting: true } as IntersectionObserverEntry]);
    expect(calls).toEqual(['second']);
  });

  it('observes again when a fetch settles, so a sentinel still in view loads the next page', () => {
    const { result, rerender } = renderHook(
      ({ isFetchingNextPage }: { isFetchingNextPage: boolean }) =>
        useIntersectionLoadMore({ onLoadMore: vi.fn(), hasNextPage: true, isFetchingNextPage }),
      { initialProps: { isFetchingNextPage: false } },
    );
    act(() => result.current.sentinelRef(document.createElement('div')));
    expect(observerCount).toBe(1);

    rerender({ isFetchingNextPage: true });
    expect(mockDisconnect).toHaveBeenCalledTimes(1);

    rerender({ isFetchingNextPage: false });
    expect(observerCount).toBe(2);
  });

  it('supports a custom observer root', () => {
    const root = document.createElement('div');
    const onLoadMore = vi.fn();
    const { result } = renderHook(() =>
      useIntersectionLoadMore({
        onLoadMore,
        hasNextPage: true,
        isFetchingNextPage: false,
        root,
      })
    );

    act(() => result.current.sentinelRef(document.createElement('div')));
    expect(lastObserverOptions?.root).toBe(root);
  });

  it('exposes a headless sentinel ref', async () => {
    const onLoadMore = vi.fn();
    const element = document.createElement('div');
    const { result } = renderHook(() =>
      useIntersectionLoadMore({
        onLoadMore,
        hasNextPage: true,
        isFetchingNextPage: false,
      })
    );

    act(() => {
      result.current.sentinelRef(element);
    });

    await waitFor(() => {
      expect(mockObserve).toHaveBeenCalledWith(element);
    });
  });
});
