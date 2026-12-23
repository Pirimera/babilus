import { useCallback, useEffect, useState } from 'react';

import {
  getMaxScrollPosition,
  getScrollPosition,
  scrollByLogical,
  type ScrollAxis,
} from './scroll-axis';

const DEFAULT_SCROLL_AMOUNT = 80;

export interface UseScrollOverflowOptions {
  /** Axis to measure and scroll. Default `y`. */
  axis?: ScrollAxis;
  /** Distance `scrollBackward` / `scrollForward` move by, in pixels. Default 80. */
  scrollAmount?: number;
}

export interface UseScrollOverflowReturn {
  /** Content is hidden before the visible part (above, or at the inline start). */
  canScrollBackward: boolean;
  /** Content is hidden after the visible part (below, or at the inline end). */
  canScrollForward: boolean;
  scrollBackward: () => void;
  scrollForward: () => void;
}

const NO_OVERFLOW = { backward: false, forward: false };

/**
 * Tells whether a scroll container has content hidden on either side, and
 * scrolls it in steps: the state and actions for a pair of scroll buttons.
 *
 * Stays current as the container scrolls, as it or its children resize, and
 * as children are added or removed.
 */
export function useScrollOverflow(
  element: HTMLElement | null,
  { axis = 'y', scrollAmount = DEFAULT_SCROLL_AMOUNT }: UseScrollOverflowOptions = {},
): UseScrollOverflowReturn {
  const [overflow, setOverflow] = useState(NO_OVERFLOW);

  useEffect(() => {
    if (!element) return;

    const measure = () => {
      const position = getScrollPosition(element, axis);
      const backward = position > 0;
      // One pixel of slack: fractional sizes round differently per property.
      const forward = position < getMaxScrollPosition(element, axis) - 1;
      setOverflow((current) =>
        current.backward === backward && current.forward === forward
          ? current
          : { backward, forward },
      );
    };

    const resizeObserver = new ResizeObserver(measure);
    const observeSizes = () => {
      resizeObserver.disconnect();
      resizeObserver.observe(element);
      for (const child of element.children) resizeObserver.observe(child);
    };
    // The container's own box does not change when its content grows, so the
    // children are observed too, and observed again whenever they change.
    const mutationObserver = new MutationObserver(() => {
      observeSizes();
      measure();
    });

    observeSizes();
    mutationObserver.observe(element, { childList: true });
    element.addEventListener('scroll', measure, { passive: true });
    measure();

    return () => {
      resizeObserver.disconnect();
      mutationObserver.disconnect();
      element.removeEventListener('scroll', measure);
    };
  }, [element, axis]);

  const scrollBackward = useCallback(() => {
    if (element) scrollByLogical(element, axis, -scrollAmount);
  }, [element, axis, scrollAmount]);

  const scrollForward = useCallback(() => {
    if (element) scrollByLogical(element, axis, scrollAmount);
  }, [element, axis, scrollAmount]);

  return {
    canScrollBackward: element !== null && overflow.backward,
    canScrollForward: element !== null && overflow.forward,
    scrollBackward,
    scrollForward,
  };
}
