import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useScrollOverflow } from '../src/use-scroll-overflow';

let resizeCallback: () => void = () => undefined;
let observed: Element[] = [];

beforeEach(() => {
  observed = [];
  globalThis.ResizeObserver = class {
    constructor(callback: () => void) {
      resizeCallback = callback;
    }
    observe = (target: Element) => {
      observed.push(target);
    };
    disconnect = () => {
      observed = [];
    };
    unobserve = vi.fn();
  } as unknown as typeof ResizeObserver;
});

function scrollContainer({ scrollSize, clientSize, axis = 'y', direction = 'ltr' }: {
  scrollSize: number;
  clientSize: number;
  axis?: 'x' | 'y';
  direction?: 'ltr' | 'rtl';
}) {
  const element = document.createElement('div');
  element.style.direction = direction;
  const size = { scroll: scrollSize, client: clientSize };
  const [scrollProp, clientProp] =
    axis === 'x' ? ['scrollWidth', 'clientWidth'] : ['scrollHeight', 'clientHeight'];
  Object.defineProperty(element, scrollProp, { get: () => size.scroll });
  Object.defineProperty(element, clientProp, { get: () => size.client });
  const scrollBy = vi.fn();
  element.scrollBy = scrollBy as unknown as HTMLElement['scrollBy'];
  const scrollTo = (position: number) => {
    if (axis === 'x') element.scrollLeft = position;
    else element.scrollTop = position;
    element.dispatchEvent(new Event('scroll'));
  };
  return { element, size, scrollBy, scrollTo };
}

describe('useScrollOverflow', () => {
  it('reports nothing to scroll without an element or without overflow', () => {
    expect(renderHook(() => useScrollOverflow(null)).result.current).toMatchObject({
      canScrollBackward: false,
      canScrollForward: false,
    });

    const { element } = scrollContainer({ scrollSize: 50, clientSize: 50 });
    expect(renderHook(() => useScrollOverflow(element)).result.current).toMatchObject({
      canScrollBackward: false,
      canScrollForward: false,
    });
  });

  it('measures on mount and follows the scroll position', () => {
    const { element, scrollTo } = scrollContainer({ scrollSize: 200, clientSize: 50 });
    const { result } = renderHook(() => useScrollOverflow(element));
    expect(result.current).toMatchObject({ canScrollBackward: false, canScrollForward: true });

    act(() => scrollTo(60));
    expect(result.current).toMatchObject({ canScrollBackward: true, canScrollForward: true });

    act(() => scrollTo(150));
    expect(result.current).toMatchObject({ canScrollBackward: true, canScrollForward: false });
  });

  it('measures again when the container or a child resizes', () => {
    const { element, size } = scrollContainer({ scrollSize: 50, clientSize: 50 });
    const child = element.appendChild(document.createElement('div'));
    const { result } = renderHook(() => useScrollOverflow(element));
    expect(observed).toEqual([element, child]);

    act(() => {
      size.scroll = 300;
      resizeCallback();
    });

    expect(result.current.canScrollForward).toBe(true);
  });

  it('measures again when children are added', async () => {
    const { element, size } = scrollContainer({ scrollSize: 50, clientSize: 50 });
    const { result } = renderHook(() => useScrollOverflow(element));

    const child = document.createElement('div');
    await act(async () => {
      size.scroll = 300;
      element.append(child);
      // MutationObserver callbacks run in a microtask.
      await Promise.resolve();
    });

    expect(result.current.canScrollForward).toBe(true);
    expect(observed).toContain(child);
  });

  it('scrolls by the given amount along the axis', () => {
    const { element, scrollBy } = scrollContainer({ scrollSize: 200, clientSize: 50, axis: 'x' });
    const { result } = renderHook(() => useScrollOverflow(element, { axis: 'x', scrollAmount: 24 }));

    result.current.scrollForward();
    result.current.scrollBackward();

    expect(scrollBy).toHaveBeenNthCalledWith(1, { left: 24, behavior: 'smooth' });
    expect(scrollBy).toHaveBeenNthCalledWith(2, { left: -24, behavior: 'smooth' });
  });

  it('scrolls and measures towards the inline end in right-to-left layouts', () => {
    const { element, scrollBy, scrollTo } = scrollContainer({
      scrollSize: 200,
      clientSize: 50,
      axis: 'x',
      direction: 'rtl',
    });
    document.body.append(element);
    const { result } = renderHook(() => useScrollOverflow(element, { axis: 'x', scrollAmount: 24 }));

    // RTL scrollLeft is 0 at the start and negative towards the end.
    act(() => scrollTo(-30));
    result.current.scrollForward();
    result.current.scrollBackward();

    expect(result.current.canScrollBackward).toBe(true);
    expect(scrollBy).toHaveBeenNthCalledWith(1, { left: -24, behavior: 'smooth' });
    expect(scrollBy).toHaveBeenNthCalledWith(2, { left: 24, behavior: 'smooth' });
    element.remove();
  });

  it('stops listening on unmount', () => {
    const { element } = scrollContainer({ scrollSize: 200, clientSize: 50 });
    const removeEventListener = vi.spyOn(element, 'removeEventListener');
    const { unmount } = renderHook(() => useScrollOverflow(element));

    unmount();

    expect(removeEventListener).toHaveBeenCalledWith('scroll', expect.any(Function));
    expect(observed).toEqual([]);
  });
});
