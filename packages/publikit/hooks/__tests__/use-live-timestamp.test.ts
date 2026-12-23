import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useLiveTimestamp } from '../src/use-live-timestamp';

describe('useLiveTimestamp', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    global.IntersectionObserver = class MockIntersectionObserver {
      observe = vi.fn();
      disconnect = vi.fn();
      unobserve = vi.fn();
      takeRecords() {
        return [];
      }
    } as unknown as typeof IntersectionObserver;
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('returns a Date object', () => {
    const date = new Date('2025-01-01T12:00:00Z');
    const { result } = renderHook(() => useLiveTimestamp(date));
    expect(result.current).toBeInstanceOf(Date);
  });

  it('returns the current time on mount, even after the clock sat idle', () => {
    // No subscriber for a day: nothing ticked the shared clock meanwhile.
    vi.setSystemTime(Date.now() + 24 * 60 * 60 * 1000);

    const { result } = renderHook(() => useLiveTimestamp(new Date(Date.now() - 30000)));

    expect(result.current.getTime()).toBe(Date.now());
  });

  it('ticks for a recent date that joins while only old dates were subscribed', () => {
    const old = renderHook(() => useLiveTimestamp(new Date(Date.now() - 3 * 24 * 60 * 60 * 1000)));
    const recent = renderHook(() => useLiveTimestamp(new Date(Date.now() - 5000)));
    const mountedAt = recent.result.current.getTime();

    // Old dates tick hourly; the recent one is due within seconds.
    act(() => {
      vi.advanceTimersByTime(11000);
    });

    expect(recent.result.current.getTime()).toBeGreaterThan(mountedAt);
    old.unmount();
    recent.unmount();
  });

  it('keeps ticking when one of several timestamps unmounts', () => {
    const date = new Date(Date.now() - 30000);
    const first = renderHook(() => useLiveTimestamp(date));
    const second = renderHook(() => useLiveTimestamp(date));
    const mountedAt = second.result.current.getTime();

    first.unmount();
    act(() => {
      vi.advanceTimersByTime(10000);
    });

    expect(second.result.current.getTime()).toBeGreaterThan(mountedAt);
    second.unmount();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('slows down as the date ages', () => {
    vi.setSystemTime(new Date('2026-01-01T12:00:00Z'));
    const date = new Date(Date.now() - 50000);
    const { result, unmount } = renderHook(() => useLiveTimestamp(date));
    const renderedAt = () => result.current.getTime();

    // Under a minute old: every 10 seconds.
    act(() => {
      vi.advanceTimersByTime(10000);
    });
    expect(renderedAt()).toBe(Date.parse('2026-01-01T12:00:10Z'));

    // Now a minute old: the 10-second boundary passes without a render.
    act(() => {
      vi.advanceTimersByTime(10000);
    });
    expect(renderedAt()).toBe(Date.parse('2026-01-01T12:00:10Z'));

    act(() => {
      vi.advanceTimersByTime(10000);
    });
    expect(renderedAt()).toBe(Date.parse('2026-01-01T12:00:30Z'));
    unmount();
  });

  it('does not tick for an invalid date', () => {
    const invalid = new Date(Number.NaN);
    const { result, unmount } = renderHook(() => useLiveTimestamp(invalid));

    expect(result.current).toBeInstanceOf(Date);
    expect(vi.getTimerCount()).toBe(0);
    unmount();
  });

  it('pauses while the element is off screen', () => {
    let report: (isIntersecting: boolean) => void = () => undefined;
    global.IntersectionObserver = class {
      constructor(callback: IntersectionObserverCallback) {
        report = (isIntersecting) =>
          callback([{ isIntersecting } as IntersectionObserverEntry], this as never);
      }
      observe = vi.fn();
      disconnect = vi.fn();
    } as unknown as typeof IntersectionObserver;

    const element = document.createElement('time');
    const date = new Date(Date.now() - 5000);
    const { result, unmount } = renderHook(() => useLiveTimestamp(date, element));
    const mountedAt = result.current.getTime();

    act(() => report(false));
    act(() => {
      vi.advanceTimersByTime(30000);
    });
    expect(result.current.getTime()).toBe(mountedAt);

    act(() => report(true));
    expect(result.current.getTime()).toBe(Date.now());
    unmount();
  });
});
