import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import {
  useDraggablePosition,
  type UseDraggablePositionOptions,
} from './use-draggable-position';

const STORAGE_KEY = 'test-toolbar';
const ELEMENT = { width: 100, height: 40 };
let parentSize = { width: 400, height: 300 };
let resizeCallbacks: (() => void)[] = [];

/** jsdom has no layout: give the parent and the element the sizes the hook reads. */
function stubLayout() {
  const sizeOf = (element: HTMLElement) =>
    element.dataset.testid === 'parent' ? parentSize : ELEMENT;
  const define = (name: string, read: (element: HTMLElement) => unknown) =>
    vi.spyOn(HTMLElement.prototype, name as 'offsetWidth', 'get').mockImplementation(function (
      this: HTMLElement,
    ) {
      return read(this) as number;
    });
  define('offsetWidth', (element) => sizeOf(element).width);
  define('offsetHeight', (element) => sizeOf(element).height);
  define('clientWidth', (element) => sizeOf(element).width);
  define('clientHeight', (element) => sizeOf(element).height);
  define('offsetParent', (element) => element.parentElement);
}

function resizeParent(width: number, height: number) {
  parentSize = { width, height };
  act(() => resizeCallbacks.forEach((callback) => callback()));
}

function Harness(options: UseDraggablePositionOptions) {
  const { ref, style, dragging, handleProps } = useDraggablePosition({
    storageKey: STORAGE_KEY,
    ...options,
  });
  return (
    <div data-testid="parent">
      <div ref={ref} data-testid="box" data-dragging={dragging} style={style}>
        <button type="button" {...handleProps}>
          Move
        </button>
      </div>
    </div>
  );
}

function shownAt() {
  const { left, top } = screen.getByTestId('box').style;
  return { x: Number.parseFloat(left), y: Number.parseFloat(top) };
}

function storedPosition(): unknown {
  const raw = localStorage.getItem(STORAGE_KEY);
  return raw === null ? null : JSON.parse(raw);
}

/** Presses the handle and moves the pointer; the caller ends the gesture. */
function dragBy(dx: number, dy: number) {
  const handle = screen.getByRole('button', { name: 'Move' });
  const pointer = { pointerId: 1, button: 0, buttons: 1, pointerType: 'mouse' };
  fireEvent.pointerDown(handle, { ...pointer, clientX: 50, clientY: 50 });
  fireEvent.pointerMove(document, { ...pointer, clientX: 50 + dx, clientY: 50 + dy });
  // Moves are reported once per frame.
  act(() => {
    vi.advanceTimersToNextFrame();
  });
  return {
    drop: () =>
      fireEvent.pointerUp(document, { ...pointer, buttons: 0, clientX: 50 + dx, clientY: 50 + dy }),
  };
}

describe('useDraggablePosition', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    parentSize = { width: 400, height: 300 };
    resizeCallbacks = [];
    stubLayout();
    globalThis.ResizeObserver = class {
      constructor(callback: () => void) {
        resizeCallbacks.push(callback);
      }
      observe = vi.fn();
      disconnect = vi.fn();
      unobserve = vi.fn();
    } as unknown as typeof ResizeObserver;
    HTMLElement.prototype.setPointerCapture = vi.fn();
    HTMLElement.prototype.releasePointerCapture = vi.fn();
    HTMLElement.prototype.hasPointerCapture = vi.fn(() => false);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('shows the default position without storing it', () => {
    render(<Harness />);

    // Bottom centre, 12px in.
    expect(shownAt()).toEqual({ x: 150, y: 248 });
    expect(storedPosition()).toBeNull();
  });

  it('shows a stored position', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ x: 40, y: 60 }));
    render(<Harness />);
    expect(shownAt()).toEqual({ x: 40, y: 60 });
  });

  it('ignores a stored value that is not a position', () => {
    localStorage.setItem(STORAGE_KEY, '{"x":1}');
    render(<Harness />);
    expect(shownAt()).toEqual({ x: 150, y: 248 });
  });

  it('moves in when the parent shrinks and back when it grows, keeping what the user chose', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ x: 280, y: 240 }));
    render(<Harness />);

    resizeParent(200, 150);
    expect(shownAt()).toEqual({ x: 88, y: 98 });
    expect(storedPosition()).toEqual({ x: 280, y: 240 });

    resizeParent(400, 300);
    expect(shownAt()).toEqual({ x: 280, y: 240 });
  });

  it('follows a default position that changes while the user has not moved it', () => {
    const { rerender } = render(<Harness getDefaultPosition={() => ({ x: 20, y: 20 })} />);
    expect(shownAt()).toEqual({ x: 20, y: 20 });

    rerender(<Harness getDefaultPosition={() => ({ x: 60, y: 90 })} />);
    expect(shownAt()).toEqual({ x: 60, y: 90 });
  });

  it('follows the pointer, clamped, and stores where it was dropped', () => {
    const onDraggingChange = vi.fn();
    const onDragMove = vi.fn();
    const onDragEnd = vi.fn();
    render(
      <Harness onDraggingChange={onDraggingChange} onDragMove={onDragMove} onDragEnd={onDragEnd} />,
    );

    const drag = dragBy(-100, -500);
    expect(shownAt()).toEqual({ x: 50, y: 12 });
    expect(screen.getByTestId('box')).toHaveAttribute('data-dragging', 'true');
    expect(onDraggingChange).toHaveBeenLastCalledWith(true);
    expect(onDragMove).toHaveBeenCalledWith(expect.objectContaining({ clientX: -50, clientY: -450 }));
    expect(storedPosition()).toBeNull();

    drag.drop();
    expect(storedPosition()).toEqual({ x: 50, y: 12 });
    expect(screen.getByTestId('box')).toHaveAttribute('data-dragging', 'false');
    expect(onDraggingChange).toHaveBeenLastCalledWith(false);
    expect(onDragEnd).toHaveBeenCalledWith(
      expect.objectContaining({ position: { x: 50, y: 12 } }),
    );
  });

  it('keeps clear of obstacles while dragging', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ x: 20, y: 120 }));
    render(<Harness obstacles={[{ x: 12, y: 12, width: 80, height: 36 }]} />);

    dragBy(0, -104);

    // Over the obstacle: pushed below it, 8px clear.
    expect(shownAt()).toEqual({ x: 20, y: 56 });
  });

  it('treats a press that does not move as a click: no drag, nothing stored', () => {
    const onDraggingChange = vi.fn();
    render(<Harness onDraggingChange={onDraggingChange} />);

    dragBy(1, 1).drop();

    expect(onDraggingChange).not.toHaveBeenCalled();
    expect(shownAt()).toEqual({ x: 150, y: 248 });
    expect(storedPosition()).toBeNull();
  });

  it('puts the element back when Escape cancels the drag', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ x: 40, y: 60 }));
    const onDragEnd = vi.fn();
    render(<Harness onDragEnd={onDragEnd} />);

    dragBy(100, 100);
    expect(shownAt()).toEqual({ x: 140, y: 160 });

    fireEvent.keyDown(document, { key: 'Escape' });

    expect(shownAt()).toEqual({ x: 40, y: 60 });
    expect(storedPosition()).toEqual({ x: 40, y: 60 });
    expect(onDragEnd).not.toHaveBeenCalled();
  });

  it('drops the chosen position when onDragEnd returns false', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ x: 40, y: 60 }));
    render(<Harness onDragEnd={() => false} />);

    dragBy(100, 100).drop();

    expect(storedPosition()).toBeNull();
    expect(shownAt()).toEqual({ x: 150, y: 248 });
  });

  it('moves with Alt and the arrow keys, and stores the result', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ x: 40, y: 60 }));
    render(<Harness />);
    const handle = screen.getByRole('button', { name: 'Move' });

    fireEvent.keyDown(handle, { key: 'ArrowRight', altKey: true });
    expect(shownAt()).toEqual({ x: 48, y: 60 });

    fireEvent.keyDown(handle, { key: 'ArrowUp', altKey: true, shiftKey: true });
    expect(shownAt()).toEqual({ x: 48, y: 20 });
    expect(storedPosition()).toEqual({ x: 48, y: 20 });

    // Plain arrows are left alone: a toolbar moves focus with them.
    fireEvent.keyDown(handle, { key: 'ArrowRight' });
    expect(shownAt()).toEqual({ x: 48, y: 20 });
  });

  it('does nothing while disabled', () => {
    render(<Harness enabled={false} />);

    expect(screen.getByTestId('box').style.position).toBe('');
    dragBy(100, 100).drop();
    expect(storedPosition()).toBeNull();
  });
});
