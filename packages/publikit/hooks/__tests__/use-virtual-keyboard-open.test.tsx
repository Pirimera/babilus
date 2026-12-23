import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { useVirtualKeyboardOpen } from '../src';

class FakeVisualViewport extends EventTarget {
  height: number;
  scale = 1;

  constructor(height: number) {
    super();
    this.height = height;
  }

  resizeTo(height: number, scale = 1) {
    this.height = height;
    this.scale = scale;
    this.dispatchEvent(new Event('resize'));
  }
}

const originalViewport = window.visualViewport;

function installViewport(height: number): FakeVisualViewport {
  const viewport = new FakeVisualViewport(height);
  Object.defineProperty(window, 'visualViewport', { configurable: true, value: viewport });
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: 800 });
  return viewport;
}

afterEach(() => {
  Object.defineProperty(window, 'visualViewport', { configurable: true, value: originalViewport });
});

describe('useVirtualKeyboardOpen', () => {
  it('follows the visual viewport shrinking under a keyboard', () => {
    const viewport = installViewport(800);
    const { result } = renderHook(() => useVirtualKeyboardOpen());
    expect(result.current).toBe(false);

    act(() => viewport.resizeTo(450));
    expect(result.current).toBe(true);

    act(() => viewport.resizeTo(800));
    expect(result.current).toBe(false);
  });

  it('ignores pinch zoom and small toolbar changes', () => {
    const viewport = installViewport(800);
    const { result } = renderHook(() => useVirtualKeyboardOpen());

    act(() => viewport.resizeTo(400, 2));
    expect(result.current).toBe(false);

    act(() => viewport.resizeTo(720));
    expect(result.current).toBe(false);
  });

  it('is false without visualViewport', () => {
    Object.defineProperty(window, 'visualViewport', { configurable: true, value: undefined });
    const { result } = renderHook(() => useVirtualKeyboardOpen());
    expect(result.current).toBe(false);
  });
});
