import { describe, it, expect, beforeEach, vi } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useIsMobile } from '../src/use-mobile';
import { useMediaQuery } from '../src/use-media-query';

function mockMatchMedia(matches: boolean) {
  const listeners = new Map<string, (event: MediaQueryListEvent) => void>();
  let currentMatches = matches;

  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    get matches() {
      return currentMatches;
    },
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn((event: string, handler: (event: MediaQueryListEvent) => void) => {
      listeners.set(event, handler);
    }),
    removeEventListener: vi.fn((event: string) => {
      listeners.delete(event);
    }),
    dispatchEvent: vi.fn(),
    _trigger: (nextMatches: boolean) => {
      currentMatches = nextMatches;
      listeners.get('change')?.({ matches: nextMatches } as MediaQueryListEvent);
    },
  }));
}

describe('useIsMobile', () => {
  beforeEach(() => {
    mockMatchMedia(false);
  });

  it('returns false for desktop', () => {
    const { result } = renderHook(() => useIsMobile());
    expect(result.current).toBe(false);
  });

  it('returns true for mobile', () => {
    mockMatchMedia(true);
    const { result } = renderHook(() => useIsMobile());
    expect(result.current).toBe(true);
  });

  it('updates on media query change', () => {
    const { result } = renderHook(() => useIsMobile());
    const mql = window.matchMedia('(max-width: 767px)') as MediaQueryList & {
      _trigger?: (matches: boolean) => void;
    };

    act(() => {
      mql._trigger?.(true);
    });

    expect(result.current).toBe(true);
  });

  it('supports custom breakpoints', () => {
    renderHook(() => useIsMobile({ breakpoint: 1024 }));
    expect(window.matchMedia).toHaveBeenCalledWith('(max-width: 1023px)');
  });
});

describe('useMediaQuery', () => {
  beforeEach(() => {
    mockMatchMedia(true);
  });

  it('subscribes to arbitrary media queries', () => {
    const { result } = renderHook(() => useMediaQuery('(min-width: 1200px)'));
    expect(window.matchMedia).toHaveBeenCalledWith('(min-width: 1200px)');
    expect(result.current).toBe(true);
  });
});
