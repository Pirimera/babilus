export type ScrollAxis = 'x' | 'y';

/**
 * In right-to-left layouts `scrollLeft` is 0 at the inline start and goes
 * negative towards the end; flip it so positions and deltas stay logical
 * (0 = start, growing towards the end) on both directions.
 */
function inlineSign(element: HTMLElement): 1 | -1 {
  return getComputedStyle(element).direction === 'rtl' ? -1 : 1;
}

export function getScrollPosition(element: HTMLElement, axis: ScrollAxis): number {
  return axis === 'x' ? element.scrollLeft * inlineSign(element) : element.scrollTop;
}

export function setScrollPosition(element: HTMLElement, axis: ScrollAxis, position: number): void {
  if (axis === 'x') {
    element.scrollLeft = position * inlineSign(element);
  } else {
    element.scrollTop = position;
  }
}

export function scrollByLogical(element: HTMLElement, axis: ScrollAxis, delta: number): void {
  element.scrollBy(
    axis === 'x'
      ? { left: delta * inlineSign(element), behavior: 'smooth' }
      : { top: delta, behavior: 'smooth' },
  );
}

/** How far the element can scroll from its start. */
export function getMaxScrollPosition(element: HTMLElement, axis: ScrollAxis): number {
  return axis === 'x'
    ? element.scrollWidth - element.clientWidth
    : element.scrollHeight - element.clientHeight;
}
