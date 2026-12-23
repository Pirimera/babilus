import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { Pencil, Type } from 'lucide-react';
import { FloatingToolbar } from './floating-toolbar';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  localStorage.clear();
});

describe('FloatingToolbar', () => {
  it('is one tab stop and moves between items with arrow keys', () => {
    render(
      <FloatingToolbar
        labels={{ toolbar: 'Tools' }}
        items={[
          { id: 'bold', label: 'Bold', icon: Type, onClick: vi.fn() },
          { type: 'separator', id: 'sep' },
          { id: 'edit', label: 'Edit', icon: Pencil, onClick: vi.fn() },
        ]}
      />,
    );

    const bold = screen.getByRole('button', { name: 'Bold' });
    const edit = screen.getByRole('button', { name: 'Edit' });
    expect(screen.getByRole('toolbar', { name: 'Tools' })).toBeInTheDocument();
    expect(bold).toHaveAttribute('tabindex', '0');
    expect(edit).toHaveAttribute('tabindex', '-1');

    bold.focus();
    fireEvent.keyDown(bold, { key: 'ArrowRight' });
    expect(edit).toHaveFocus();
  });

  it('runs a group child from its menu', async () => {
    const onPen = vi.fn();
    render(
      <FloatingToolbar
        items={[
          {
            type: 'group',
            id: 'draw',
            label: 'Drawing tools',
            items: [
              { id: 'type', label: 'Text', icon: Type, onClick: vi.fn() },
              { id: 'pen', label: 'Pen', icon: Pencil, onClick: onPen },
            ],
          },
        ]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Drawing tools' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Pen' }));

    expect(onPen).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Pen' })).toBeInTheDocument();
  });

  describe('draggable', () => {
    /** jsdom has no layout: a 100×40 toolbar in a 400×300 parent. */
    function stubLayout() {
      const define = (name: string, read: (element: HTMLElement) => unknown) =>
        vi.spyOn(HTMLElement.prototype, name as 'offsetWidth', 'get').mockImplementation(function (
          this: HTMLElement,
        ) {
          return read(this) as number;
        });
      const isToolbar = (element: HTMLElement) => element.getAttribute('role') === 'toolbar';
      define('offsetWidth', (element) => (isToolbar(element) ? 100 : 400));
      define('offsetHeight', (element) => (isToolbar(element) ? 40 : 300));
      define('clientWidth', () => 400);
      define('clientHeight', () => 300);
      define('offsetParent', (element) => element.parentElement);
      HTMLElement.prototype.setPointerCapture = vi.fn();
      HTMLElement.prototype.releasePointerCapture = vi.fn();
      HTMLElement.prototype.hasPointerCapture = vi.fn(() => false);
    }

    const items = [{ id: 'bold', label: 'Bold', icon: Type, onClick: vi.fn() }];
    const position = () => {
      const { left, top } = screen.getByRole('toolbar').style;
      return { x: Number.parseFloat(left), y: Number.parseFloat(top) };
    };

    it('moves with Alt and an arrow on the handle, without moving focus', () => {
      stubLayout();
      render(<FloatingToolbar draggable storageKey="tools" labels={{ move: 'Move toolbar' }} items={items} />);
      const handle = screen.getByRole('button', { name: 'Move toolbar' });
      expect(position()).toEqual({ x: 150, y: 248 });

      handle.focus();
      fireEvent.keyDown(handle, { key: 'ArrowLeft', altKey: true });

      expect(position()).toEqual({ x: 142, y: 248 });
      expect(handle).toHaveFocus();
    });

    it('starts from the default position after a drop changes the orientation', () => {
      vi.useFakeTimers();
      stubLayout();
      const onOrientationChange = vi.fn();
      render(
        <FloatingToolbar
          draggable
          storageKey="tools"
          labels={{ move: 'Move toolbar' }}
          items={items}
          onOrientationChange={onOrientationChange}
          orientationDropZones={[{ orientation: 'vertical', containsPoint: (x) => x < 20 }]}
        />,
      );
      const handle = screen.getByRole('button', { name: 'Move toolbar' });
      const pointer = { pointerId: 1, button: 0, buttons: 1, pointerType: 'mouse' };

      fireEvent.pointerDown(handle, { ...pointer, clientX: 200, clientY: 200 });
      fireEvent.pointerMove(document, { ...pointer, clientX: 10, clientY: 100 });
      act(() => {
        vi.advanceTimersToNextFrame();
      });
      fireEvent.pointerUp(document, { ...pointer, buttons: 0, clientX: 10, clientY: 100 });

      expect(onOrientationChange).toHaveBeenLastCalledWith('vertical');
      // Vertical default: left edge, vertically centred. Not where it was dropped.
      expect(position()).toEqual({ x: 12, y: 130 });
      expect(localStorage.getItem('tools')).toBeNull();
    });
  });
});
