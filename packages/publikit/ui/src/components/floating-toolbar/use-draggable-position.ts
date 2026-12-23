import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from 'react';
import { useLatestRef } from '@publikit/hooks';
import { bindDrag, dragThreshold } from '@ui-sdk/core';

import {
  clampDraggablePosition,
  defaultDraggablePosition,
  DEFAULT_DRAG_MARGIN,
  DEFAULT_DRAG_OBSTACLE_GAP,
  type DraggableInsetsInput,
  type DraggableObstacle,
  type DraggablePointerPoint,
  type DraggablePosition,
} from './draggable-geometry';

export interface UseDraggablePositionOptions {
  /** When false, position/drag are inactive. Default true. */
  enabled?: boolean;
  /** Keep the position the user chose in localStorage under this key. */
  storageKey?: string;
  /**
   * Inset from parent edges when clamping. Number applies to all sides
   * (default 12). Pass a partial object for asymmetric edge padding.
   */
  margin?: DraggableInsetsInput;
  /**
   * Regions the dragged element must not overlap (parent-local coords).
   * Typical use: fixed chrome chips (undo/redo, zoom).
   */
  obstacles?: readonly DraggableObstacle[];
  /** Extra gap kept between the element and each obstacle. Default 8. */
  obstacleGap?: number;
  /** Where the element sits until the user moves it. Default bottom centre. */
  getDefaultPosition?: (element: HTMLElement, parent: HTMLElement) => DraggablePosition;
  onDraggingChange?: (dragging: boolean) => void;
  onDragMove?: (point: DraggablePointerPoint) => void;
  /**
   * The drag was dropped. Return `false` to not keep the dropped position: the
   * element then goes back to its default, as nothing is chosen any more.
   */
  onDragEnd?: (point: DraggablePointerPoint & { position: DraggablePosition }) => void | false;
}

export interface UseDraggablePositionReturn {
  ref: RefObject<HTMLDivElement | null>;
  /** Where the element is shown, or null until it has been measured. */
  position: DraggablePosition | null;
  style: CSSProperties | undefined;
  dragging: boolean;
  /** Spread on the drag handle. */
  handleProps: {
    onPointerDown: (event: ReactPointerEvent<HTMLElement>) => void;
    onKeyDown: (event: ReactKeyboardEvent<HTMLElement>) => void;
  };
}

const NO_OBSTACLES: readonly DraggableObstacle[] = [];

/** How far Alt with an arrow moves the element, and with Shift held too. */
const KEY_STEP = 8;
const KEY_LARGE_STEP = 40;

const ARROW_DIRECTIONS: Record<string, readonly [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

function readStoredPosition(storageKey: string | undefined): DraggablePosition | null {
  if (!storageKey) return null;
  try {
    const raw = localStorage.getItem(storageKey);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<DraggablePosition>;
    if (typeof parsed.x !== 'number' || typeof parsed.y !== 'number') return null;
    return { x: parsed.x, y: parsed.y };
  } catch {
    // Storage can be blocked, and the value can be anything.
    return null;
  }
}

function writeStoredPosition(storageKey: string | undefined, position: DraggablePosition | null) {
  if (!storageKey) return;
  try {
    if (position) localStorage.setItem(storageKey, JSON.stringify(position));
    else localStorage.removeItem(storageKey);
  } catch {
    // Storage can be blocked or full; the position then lasts for this visit only.
  }
}

/**
 * Lets the user place an absolutely positioned element inside its offset
 * parent, by dragging a handle or with Alt and the arrow keys on it.
 *
 * Two positions are kept apart. The one the user chose is stored. The one
 * shown is the chosen one (or the default) fitted into the space there is now,
 * and is never stored: when the parent shrinks the element moves in, and when
 * it grows again the element returns to where the user put it.
 */
export function useDraggablePosition(
  options: UseDraggablePositionOptions = {},
): UseDraggablePositionReturn {
  const {
    enabled = true,
    storageKey,
    margin = DEFAULT_DRAG_MARGIN,
    obstacles = NO_OBSTACLES,
    obstacleGap = DEFAULT_DRAG_OBSTACLE_GAP,
    getDefaultPosition,
  } = options;

  const rootRef = useRef<HTMLDivElement>(null);
  // Drag and resize callbacks outlive a render and read the current options here.
  const latest = useLatestRef({ ...options, storageKey, margin, obstacles, obstacleGap });

  const [stored, setStored] = useState(() => ({
    storageKey,
    chosen: readStoredPosition(storageKey),
  }));
  if (stored.storageKey !== storageKey) {
    setStored({ storageKey, chosen: readStoredPosition(storageKey) });
  }
  const { chosen } = stored;

  const [position, setPosition] = useState<DraggablePosition | null>(null);
  const positionRef = useRef<DraggablePosition | null>(null);
  const [dragging, setDragging] = useState(false);
  const stopDragRef = useRef<(() => void) | null>(null);

  const show = useCallback((next: DraggablePosition) => {
    positionRef.current = next;
    setPosition((current) =>
      current && current.x === next.x && current.y === next.y ? current : next,
    );
  }, []);

  const choose = useCallback(
    (next: DraggablePosition | null) => {
      const key = latest.current.storageKey;
      setStored({ storageKey: key, chosen: next });
      writeStoredPosition(key, next);
    },
    [latest],
  );

  /** `target` fitted into the parent as it is now; the default position for `null`. */
  const fit = useCallback(
    (target: DraggablePosition | null): DraggablePosition | null => {
      const element = rootRef.current;
      const parent = element?.offsetParent as HTMLElement | null;
      if (!element || !parent) return null;
      const current = latest.current;
      if (target) {
        return clampDraggablePosition(
          target.x,
          target.y,
          element,
          parent,
          current.margin,
          current.obstacles,
          current.obstacleGap,
        );
      }
      return (
        current.getDefaultPosition?.(element, parent) ??
        defaultDraggablePosition(
          element,
          parent,
          current.margin,
          current.obstacles,
          current.obstacleGap,
        )
      );
    },
    [latest],
  );

  // Before paint, and again whenever the space changes: the parent or the
  // element resizes, or the insets and obstacles do.
  useLayoutEffect(() => {
    if (!enabled) return;
    const element = rootRef.current;
    const parent = element?.offsetParent;
    if (!element || !parent) return;

    const place = () => {
      // A drag fits every move itself, from where it started.
      if (stopDragRef.current) return;
      const next = fit(chosen);
      if (next) show(next);
    };

    place();
    const observer = new ResizeObserver(place);
    observer.observe(parent);
    observer.observe(element);
    return () => observer.disconnect();
  }, [enabled, chosen, margin, obstacles, obstacleGap, getDefaultPosition, fit, show]);

  useEffect(() => () => stopDragRef.current?.(), []);

  const onPointerDown = (event: ReactPointerEvent<HTMLElement>) => {
    if (!enabled || event.button !== 0) return;
    const element = rootRef.current;
    const origin = positionRef.current;
    if (!element || !origin) return;

    const startX = event.clientX;
    const startY = event.clientY;
    let started = false;
    let last = origin;

    stopDragRef.current?.();
    stopDragRef.current = bindDrag(event.currentTarget, event.nativeEvent, {
      // A press that barely moves stays a click on the handle.
      threshold: dragThreshold,
      cancelOnEscape: true,
      onStart: () => {
        started = true;
        setDragging(true);
        latest.current.onDraggingChange?.(true);
      },
      onMove: ({ x, y }) => {
        const next = fit({ x: origin.x + (x - startX), y: origin.y + (y - startY) });
        if (!next) return;
        last = next;
        show(next);
        latest.current.onDragMove?.({ clientX: x, clientY: y, element });
      },
      onEnd: (end, canceled) => {
        stopDragRef.current = null;
        if (!started) return;
        setDragging(false);
        latest.current.onDraggingChange?.(false);
        if (canceled) {
          // Escape, or the browser took the pointer: back to where it was.
          show(origin);
          return;
        }
        const keep = latest.current.onDragEnd?.({
          clientX: end.clientX,
          clientY: end.clientY,
          position: last,
          element,
        });
        if (keep === false) {
          choose(null);
          const fallback = fit(null);
          if (fallback) show(fallback);
          return;
        }
        choose(last);
      },
    });
  };

  // Alt with an arrow, as plain arrows move focus between a toolbar's buttons.
  const onKeyDown = (event: ReactKeyboardEvent<HTMLElement>) => {
    const direction = ARROW_DIRECTIONS[event.key];
    const current = positionRef.current;
    if (!enabled || !event.altKey || !direction || !current) return;

    event.preventDefault();
    event.stopPropagation();
    const step = event.shiftKey ? KEY_LARGE_STEP : KEY_STEP;
    const next = fit({ x: current.x + direction[0] * step, y: current.y + direction[1] * step });
    if (!next) return;
    show(next);
    choose(next);
  };

  return {
    ref: rootRef,
    position: enabled ? position : null,
    style:
      enabled && position
        ? { position: 'absolute', left: position.x, top: position.y }
        : undefined,
    dragging,
    handleProps: { onPointerDown, onKeyDown },
  };
}
