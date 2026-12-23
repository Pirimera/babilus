/**
 * Where an absolutely positioned element may sit inside its offset parent:
 * inside the edge insets, clear of obstacles. Pure geometry, no DOM writes.
 */

export interface DraggablePosition {
  x: number;
  y: number;
}

export interface DraggablePointerPoint {
  clientX: number;
  clientY: number;
  /** Dragged root element (for rect hit-testing against drop zones). */
  element: HTMLElement;
}

/** Per-edge inset from the offset parent when clamping. */
export type DraggableEdgeInsets = {
  top: number;
  right: number;
  bottom: number;
  left: number;
};

export type DraggableInsetsInput = number | Partial<DraggableEdgeInsets>;

/** Axis-aligned rect in the offset parent's coordinate space. */
export type DraggableObstacle = {
  x: number;
  y: number;
  width: number;
  height: number;
};

export const DEFAULT_DRAG_MARGIN = 12;
export const DEFAULT_DRAG_OBSTACLE_GAP = 8;

export function resolveDraggableInsets(
  margin: DraggableInsetsInput = DEFAULT_DRAG_MARGIN,
): DraggableEdgeInsets {
  if (typeof margin === 'number') {
    return { top: margin, right: margin, bottom: margin, left: margin };
  }
  return {
    top: margin.top ?? DEFAULT_DRAG_MARGIN,
    right: margin.right ?? DEFAULT_DRAG_MARGIN,
    bottom: margin.bottom ?? DEFAULT_DRAG_MARGIN,
    left: margin.left ?? DEFAULT_DRAG_MARGIN,
  };
}

function clampToInsets(
  x: number,
  y: number,
  elementWidth: number,
  elementHeight: number,
  parentWidth: number,
  parentHeight: number,
  insets: DraggableEdgeInsets,
): DraggablePosition {
  const maxX = Math.max(insets.left, parentWidth - elementWidth - insets.right);
  const maxY = Math.max(insets.top, parentHeight - elementHeight - insets.bottom);
  return {
    x: Math.min(Math.max(insets.left, x), maxX),
    y: Math.min(Math.max(insets.top, y), maxY),
  };
}

function rectsOverlap(
  a: DraggableObstacle,
  b: DraggableObstacle,
): boolean {
  return !(
    a.x + a.width <= b.x ||
    b.x + b.width <= a.x ||
    a.y + a.height <= b.y ||
    b.y + b.height <= a.y
  );
}

function expandObstacle(
  obstacle: DraggableObstacle,
  gap: number,
): DraggableObstacle {
  return {
    x: obstacle.x - gap,
    y: obstacle.y - gap,
    width: obstacle.width + gap * 2,
    height: obstacle.height + gap * 2,
  };
}

/**
 * Push `position` out of any overlapping obstacles, staying inside edge insets.
 * Prefers the shortest axis-aligned escape for each collision.
 */
export function avoidDraggableObstacles(
  position: DraggablePosition,
  elementWidth: number,
  elementHeight: number,
  parentWidth: number,
  parentHeight: number,
  insets: DraggableEdgeInsets,
  obstacles: readonly DraggableObstacle[],
  gap = DEFAULT_DRAG_OBSTACLE_GAP,
): DraggablePosition {
  if (obstacles.length === 0) return position;

  let { x, y } = position;
  const maxPasses = obstacles.length + 2;

  for (let pass = 0; pass < maxPasses; pass += 1) {
    const elementRect: DraggableObstacle = {
      x,
      y,
      width: elementWidth,
      height: elementHeight,
    };
    let resolved = true;

    for (const obstacle of obstacles) {
      if (obstacle.width <= 0 || obstacle.height <= 0) continue;
      const blocked = expandObstacle(obstacle, gap);
      if (!rectsOverlap(elementRect, blocked)) continue;

      const candidates = [
        { x: blocked.x - elementWidth, y },
        { x: blocked.x + blocked.width, y },
        { x, y: blocked.y - elementHeight },
        { x, y: blocked.y + blocked.height },
      ].map((candidate) =>
        clampToInsets(
          candidate.x,
          candidate.y,
          elementWidth,
          elementHeight,
          parentWidth,
          parentHeight,
          insets,
        ),
      );

      let best: DraggablePosition | null = null;
      let bestDist = Number.POSITIVE_INFINITY;
      for (const candidate of candidates) {
        const candidateRect: DraggableObstacle = {
          x: candidate.x,
          y: candidate.y,
          width: elementWidth,
          height: elementHeight,
        };
        if (rectsOverlap(candidateRect, blocked)) continue;
        const dist =
          Math.abs(candidate.x - x) + Math.abs(candidate.y - y);
        if (dist < bestDist) {
          best = candidate;
          bestDist = dist;
        }
      }

      if (!best) continue;
      x = best.x;
      y = best.y;
      elementRect.x = x;
      elementRect.y = y;
      resolved = false;
    }

    if (resolved) break;
  }

  return { x, y };
}

export function clampDraggablePosition(
  x: number,
  y: number,
  element: HTMLElement,
  parent: HTMLElement,
  margin: DraggableInsetsInput = DEFAULT_DRAG_MARGIN,
  obstacles: readonly DraggableObstacle[] = [],
  obstacleGap = DEFAULT_DRAG_OBSTACLE_GAP,
): DraggablePosition {
  const insets = resolveDraggableInsets(margin);
  const edged = clampToInsets(
    x,
    y,
    element.offsetWidth,
    element.offsetHeight,
    parent.clientWidth,
    parent.clientHeight,
    insets,
  );
  return avoidDraggableObstacles(
    edged,
    element.offsetWidth,
    element.offsetHeight,
    parent.clientWidth,
    parent.clientHeight,
    insets,
    obstacles,
    obstacleGap,
  );
}

/** Bottom centre of the parent. */
export function defaultDraggablePosition(
  element: HTMLElement,
  parent: HTMLElement,
  margin: DraggableInsetsInput = DEFAULT_DRAG_MARGIN,
  obstacles: readonly DraggableObstacle[] = [],
  obstacleGap = DEFAULT_DRAG_OBSTACLE_GAP,
): DraggablePosition {
  const insets = resolveDraggableInsets(margin);
  return clampDraggablePosition(
    Math.round((parent.clientWidth - element.offsetWidth) / 2),
    parent.clientHeight - element.offsetHeight - insets.bottom,
    element,
    parent,
    margin,
    obstacles,
    obstacleGap,
  );
}
