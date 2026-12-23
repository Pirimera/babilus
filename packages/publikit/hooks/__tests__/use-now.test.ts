import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useNow } from '../src/use-now';

function setTabHidden(hidden: boolean) {
  Object.defineProperty(document, 'hidden', { configurable: true, value: hidden });
  document.dispatchEvent(new Event('visibilitychange'));
}

describe('useNow', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-01-01T12:00:20.400Z'));
  });

  afterEach(() => {
    setTabHidden(false);
    vi.useRealTimers();
  });

  it('returns the current time on mount, even after the clock sat idle', () => {
    renderHook(() => useNow(60_000)).unmount();
    vi.setSystemTime(new Date('2026-01-02T08:00:00Z'));

    const { result } = renderHook(() => useNow(60_000));

    expect(result.current).toBe(Date.now());
  });

  it('ticks on wall-clock multiples of the interval', () => {
    const { result } = renderHook(() => useNow(60_000));
    const mountedAt = result.current;

    // 12:00:20.4 → the minute turns over 39.6s later, not a full minute later.
    act(() => {
      vi.advanceTimersByTime(39_500);
    });
    expect(result.current).toBe(mountedAt);

    act(() => {
      vi.advanceTimersByTime(100);
    });
    expect(result.current).toBe(Date.parse('2026-01-01T12:01:00Z'));

    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(result.current).toBe(Date.parse('2026-01-01T12:02:00Z'));
  });

  it('runs one timer for all components on the same interval', () => {
    const setTimeoutSpy = vi.spyOn(globalThis, 'setTimeout');
    const first = renderHook(() => useNow(1000));
    const second = renderHook(() => useNow(1000));
    expect(setTimeoutSpy).toHaveBeenCalledTimes(1);

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(first.result.current).toBe(second.result.current);

    first.unmount();
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(second.result.current).toBe(Date.parse('2026-01-01T12:00:22Z'));

    second.unmount();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('brings a slow clock up to date for a component that joins between ticks', () => {
    const early = renderHook(() => useNow(3_600_000));
    act(() => {
      vi.advanceTimersByTime(20 * 60_000);
    });

    const late = renderHook(() => useNow(3_600_000));

    expect(late.result.current).toBe(Date.now());
    expect(early.result.current).toBe(Date.now());
  });

  it('stops while the tab is hidden and ticks at once when it shows again', () => {
    const { result } = renderHook(() => useNow(1000));
    const mountedAt = result.current;

    act(() => setTabHidden(true));
    act(() => {
      vi.advanceTimersByTime(30_000);
    });
    expect(result.current).toBe(mountedAt);

    act(() => setTabHidden(false));
    expect(result.current).toBe(Date.now());
  });

  it('does not tick when disabled', () => {
    const { result } = renderHook(() => useNow(1000, { enabled: false }));
    const mountedAt = result.current;

    act(() => {
      vi.advanceTimersByTime(5000);
    });

    expect(result.current).toBe(mountedAt);
    expect(vi.getTimerCount()).toBe(0);
  });
});
