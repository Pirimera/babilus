import { describe, expect, it } from 'vitest';
import {
  avoidDraggableObstacles,
  clampDraggablePosition,
  defaultDraggablePosition,
  resolveDraggableInsets,
} from './draggable-geometry';

function fakeEl(width: number, height: number): HTMLElement {
  return {
    offsetWidth: width,
    offsetHeight: height,
    clientWidth: width,
    clientHeight: height,
  } as HTMLElement;
}

describe('draggable geometry', () => {
  it('clamps position inside parent margins', () => {
    const element = fakeEl(100, 40);
    const parent = fakeEl(400, 300);
    expect(clampDraggablePosition(-50, -20, element, parent)).toEqual({ x: 12, y: 12 });
    expect(clampDraggablePosition(999, 999, element, parent)).toEqual({ x: 288, y: 248 });
  });

  it('resolves number and partial edge insets', () => {
    expect(resolveDraggableInsets(8)).toEqual({ top: 8, right: 8, bottom: 8, left: 8 });
    expect(resolveDraggableInsets({ top: 56 })).toEqual({
      top: 56,
      right: 12,
      bottom: 12,
      left: 12,
    });
  });

  it('clamps below a reserved top inset', () => {
    const element = fakeEl(100, 40);
    const parent = fakeEl(400, 300);
    expect(clampDraggablePosition(20, 0, element, parent, { top: 56 })).toEqual({
      x: 20,
      y: 56,
    });
    expect(clampDraggablePosition(20, 80, element, parent, { top: 56 })).toEqual({
      x: 20,
      y: 80,
    });
  });

  it('pushes out of chrome obstacles but keeps the gap between them free', () => {
    const element = fakeEl(80, 40);
    const parent = fakeEl(400, 300);
    const undo = { x: 12, y: 12, width: 80, height: 36 };
    const zoom = { x: 300, y: 12, width: 88, height: 32 };
    const obstacles = [undo, zoom];

    // Over undo → push below (shortest escape with gap 8).
    expect(
      clampDraggablePosition(20, 16, element, parent, 12, obstacles, 8),
    ).toEqual({ x: 20, y: 56 });

    // Between the chips → allowed.
    expect(
      clampDraggablePosition(160, 12, element, parent, 12, obstacles, 8),
    ).toEqual({ x: 160, y: 12 });
  });

  it('avoidDraggableObstacles prefers the nearest free side', () => {
    const insets = resolveDraggableInsets(12);
    const next = avoidDraggableObstacles(
      { x: 20, y: 20 },
      80,
      40,
      400,
      300,
      insets,
      [{ x: 12, y: 12, width: 80, height: 36 }],
      8,
    );
    expect(next).toEqual({ x: 20, y: 56 });
  });

  it('defaults to bottom center', () => {
    const element = fakeEl(100, 40);
    const parent = fakeEl(400, 300);
    expect(defaultDraggablePosition(element, parent)).toEqual({ x: 150, y: 248 });
  });
});
