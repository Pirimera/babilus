import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useElapsedSeconds } from '../src/use-elapsed-seconds';

describe('useElapsedSeconds', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-01-01T12:00:00Z'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('returns 0 without an origin', () => {
    const { result } = renderHook(() => useElapsedSeconds(null));
    expect(result.current).toBe(0);
  });

  it('returns 0 for an origin that is not a date', () => {
    expect(renderHook(() => useElapsedSeconds('not a date')).result.current).toBe(0);
    expect(renderHook(() => useElapsedSeconds(Number.NaN)).result.current).toBe(0);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('ticks from an ISO or epoch origin', () => {
    const { result } = renderHook(() => useElapsedSeconds('2026-01-01T11:59:50Z'));
    expect(result.current).toBe(10);
    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(result.current).toBe(13);

    const epoch = renderHook(() => useElapsedSeconds(Date.parse('2026-01-01T11:59:00Z')));
    expect(epoch.result.current).toBe(63);
  });
});
