import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { usePullToRefresh } from '../src/use-pull-to-refresh';

describe('usePullToRefresh', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('attaches touch listeners after container ref is assigned', async () => {
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const addEventListener = vi.fn();
    const removeEventListener = vi.fn();

    const container = {
      scrollTop: 0,
      addEventListener,
      removeEventListener,
    } as unknown as HTMLElement;

    const { result, unmount } = renderHook(() =>
      usePullToRefresh({ onRefresh, disabled: false })
    );

    result.current.containerRef(container);

    await waitFor(() => {
      expect(addEventListener).toHaveBeenCalledWith('touchstart', expect.any(Function), {
        passive: true,
      });
    });

    unmount();

    await waitFor(() => {
      expect(removeEventListener).toHaveBeenCalled();
    });
  });

  it('refreshes when pull distance passes the threshold', async () => {
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const listeners = new Map<string, EventListener>();
    const container = {
      scrollTop: 0,
      addEventListener: vi.fn((event: string, handler: EventListener) => {
        listeners.set(event, handler);
      }),
      removeEventListener: vi.fn(),
    } as unknown as HTMLElement;

    const { result } = renderHook(() =>
      usePullToRefresh({ onRefresh, threshold: 80, resistance: 2 })
    );

    act(() => {
      result.current.containerRef(container);
    });

    await waitFor(() => {
      expect(listeners.has('touchstart')).toBe(true);
    });

    act(() => {
      listeners.get('touchstart')?.({ touches: [{ clientY: 0 }] } as unknown as TouchEvent);
      listeners.get('touchmove')?.({
        touches: [{ clientY: 200 }],
        preventDefault: vi.fn(),
      } as unknown as TouchEvent);
    });

    await waitFor(() => {
      expect(result.current.pullProgress).toBe(1);
    });

    act(() => {
      listeners.get('touchend')?.({} as TouchEvent);
    });

    expect(onRefresh).toHaveBeenCalledOnce();
    await waitFor(() => {
      expect(result.current.pullProgress).toBe(0);
    });
  });

  function listeningContainer() {
    const listeners = new Map<string, EventListener>();
    const container = {
      scrollTop: 0,
      addEventListener: vi.fn((event: string, handler: EventListener) => {
        listeners.set(event, handler);
      }),
      removeEventListener: vi.fn(),
    } as unknown as HTMLElement;
    const pull = (clientY: number) => {
      listeners.get('touchstart')?.({ touches: [{ clientY: 0 }] } as unknown as TouchEvent);
      listeners.get('touchmove')?.({
        touches: [{ clientY }],
        preventDefault: vi.fn(),
      } as unknown as TouchEvent);
    };
    return { container, listeners, pull };
  }

  it('drops the pull without refreshing when the touch is cancelled', async () => {
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const { container, listeners, pull } = listeningContainer();
    const { result } = renderHook(() => usePullToRefresh({ onRefresh, threshold: 80, resistance: 2 }));
    act(() => {
      result.current.containerRef(container);
    });
    await waitFor(() => {
      expect(listeners.has('touchcancel')).toBe(true);
    });

    act(() => pull(200));
    expect(result.current.isPulling).toBe(true);

    act(() => {
      listeners.get('touchcancel')?.({} as TouchEvent);
    });

    expect(result.current.isPulling).toBe(false);
    expect(result.current.pullDistance).toBe(0);
    expect(onRefresh).not.toHaveBeenCalled();
  });

  it('ends the pull without refreshing when disabled turns on mid-pull', async () => {
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const { container, listeners, pull } = listeningContainer();
    const { result, rerender } = renderHook(
      ({ disabled }) => usePullToRefresh({ onRefresh, threshold: 80, resistance: 2, disabled }),
      { initialProps: { disabled: false } },
    );
    act(() => {
      result.current.containerRef(container);
    });
    await waitFor(() => {
      expect(listeners.has('touchend')).toBe(true);
    });

    act(() => pull(200));
    rerender({ disabled: true });
    act(() => {
      listeners.get('touchend')?.({} as TouchEvent);
    });

    expect(result.current.isPulling).toBe(false);
    expect(result.current.pullDistance).toBe(0);
    expect(onRefresh).not.toHaveBeenCalled();
  });

  it('keeps its listeners when onRefresh is a new function each render', async () => {
    const { container, listeners, pull } = listeningContainer();
    const calls: string[] = [];
    const { result, rerender } = renderHook(
      ({ name }) =>
        usePullToRefresh({
          onRefresh: () => {
            calls.push(name);
            return Promise.resolve();
          },
          threshold: 80,
          resistance: 2,
        }),
      { initialProps: { name: 'first' } },
    );
    act(() => {
      result.current.containerRef(container);
    });
    await waitFor(() => {
      expect(listeners.has('touchend')).toBe(true);
    });
    const bound = vi.mocked(container.addEventListener).mock.calls.length;

    rerender({ name: 'second' });
    act(() => pull(200));
    await act(async () => {
      await listeners.get('touchend')?.({} as TouchEvent);
    });

    expect(vi.mocked(container.addEventListener).mock.calls.length).toBe(bound);
    expect(calls).toEqual(['second']);
  });

  it('ignores pull gestures while disabled', async () => {
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const addEventListener = vi.fn();
    const container = {
      scrollTop: 0,
      addEventListener,
      removeEventListener: vi.fn(),
    } as unknown as HTMLElement;

    const { result } = renderHook(() =>
      usePullToRefresh({ onRefresh, disabled: true })
    );

    act(() => {
      result.current.containerRef(container);
    });

    await waitFor(() => {
      expect(addEventListener).toHaveBeenCalled();
    });

    const touchStart = addEventListener.mock.calls.find(([event]) => event === 'touchstart')?.[1] as
      | ((event: TouchEvent) => void)
      | undefined;

    act(() => {
      touchStart?.({ touches: [{ clientY: 0 }] } as unknown as TouchEvent);
    });

    expect(result.current.isPulling).toBe(false);
  });
});
