import { useEffect, useEffectEvent, useRef, useState, type RefCallback } from 'react';

export interface UsePullToRefreshOptions {
  onRefresh: () => Promise<void>;
  threshold?: number;
  resistance?: number;
  disabled?: boolean;
}

export interface UsePullToRefreshReturn {
  pullDistance: number;
  isRefreshing: boolean;
  isPulling: boolean;
  /** Callback ref — attach to the scrollable container element */
  containerRef: RefCallback<HTMLElement>;
  pullProgress: number;
}

/**
 * Hook to add pull-to-refresh gesture for mobile devices.
 */
export function usePullToRefresh({
  onRefresh,
  threshold = 80,
  resistance = 2.5,
  disabled = false,
}: UsePullToRefreshOptions): UsePullToRefreshReturn {
  const [pullDistance, setPullDistanceState] = useState(0);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isPulling, setIsPulling] = useState(false);
  const [container, setContainer] = useState<HTMLElement | null>(null);

  const startYRef = useRef<number | null>(null);
  // The distance the gesture has reached, readable before the state commits.
  const pullDistanceRef = useRef(0);

  const setPullDistance = (distance: number) => {
    pullDistanceRef.current = distance;
    setPullDistanceState(distance);
  };

  const endGesture = () => {
    startYRef.current = null;
    setIsPulling(false);
  };

  const handleTouchStart = useEffectEvent((event: TouchEvent, element: HTMLElement) => {
    if (disabled || isRefreshing || element.scrollTop > 0) return;
    startYRef.current = event.touches[0].clientY;
    setIsPulling(true);
  });

  const handleTouchMove = useEffectEvent((event: TouchEvent, element: HTMLElement) => {
    if (disabled || isRefreshing || startYRef.current === null) return;

    if (element.scrollTop > 0) {
      endGesture();
      setPullDistance(0);
      return;
    }

    const diff = event.touches[0].clientY - startYRef.current;
    if (diff <= 0) return;

    const distance = Math.min(diff / resistance, threshold * 1.5);
    setPullDistance(distance);
    if (distance > 5) event.preventDefault();
  });

  const handleTouchEnd = useEffectEvent(async () => {
    // No pull in progress (none started, or a refresh is running).
    if (startYRef.current === null) return;

    // Always end the gesture, also when `disabled` turned on mid-pull;
    // only the refresh itself depends on it.
    endGesture();

    if (disabled || pullDistanceRef.current < threshold) {
      setPullDistance(0);
      return;
    }

    setIsRefreshing(true);
    setPullDistance(threshold * 0.5);

    try {
      await onRefresh();
    } finally {
      setIsRefreshing(false);
      setPullDistance(0);
    }
  });

  /** The browser took the touch over (system gesture, alert): drop the pull, no refresh. */
  const handleTouchCancel = useEffectEvent(() => {
    if (startYRef.current === null) return;
    endGesture();
    setPullDistance(0);
  });

  useEffect(() => {
    if (!container) return;

    const onTouchStart = (event: TouchEvent) => handleTouchStart(event, container);
    const onTouchMove = (event: TouchEvent) => handleTouchMove(event, container);
    const onTouchEnd = () => void handleTouchEnd();
    const onTouchCancel = () => handleTouchCancel();

    container.addEventListener('touchstart', onTouchStart, { passive: true });
    container.addEventListener('touchmove', onTouchMove, { passive: false });
    container.addEventListener('touchend', onTouchEnd, { passive: true });
    container.addEventListener('touchcancel', onTouchCancel, { passive: true });

    return () => {
      container.removeEventListener('touchstart', onTouchStart);
      container.removeEventListener('touchmove', onTouchMove);
      container.removeEventListener('touchend', onTouchEnd);
      container.removeEventListener('touchcancel', onTouchCancel);
    };
  }, [container]);

  const pullProgress = Math.min(pullDistance / threshold, 1);

  return {
    pullDistance,
    isRefreshing,
    isPulling,
    containerRef: setContainer,
    pullProgress,
  };
}
