import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { DragDrop, DragDropItem, DragDropTarget, type DragDropDetails } from './drag-drop';

const pointer = { pointerId: 1, button: 0, buttons: 1, pointerType: 'mouse' };
/** jsdom has no layout: the element "under the pointer" is whatever the test says. */
let under: Element | null = null;

beforeEach(() => {
  HTMLElement.prototype.setPointerCapture = vi.fn();
  HTMLElement.prototype.releasePointerCapture = vi.fn();
  HTMLElement.prototype.hasPointerCapture = vi.fn(() => false);
  document.elementFromPoint = () => under;
  // The pointer is near the window's top edge, where a drag scrolls the page.
  window.scrollBy = vi.fn();
});

afterEach(() => {
  cleanup();
  under = null;
});

function Example({
  onDrop,
  canDrop,
  disabled,
  count,
}: {
  onDrop?: (drop: DragDropDetails) => void;
  canDrop?: (item: string, target: string) => boolean;
  disabled?: boolean;
  count?: number;
}) {
  return (
    <DragDrop onDrop={onDrop} canDrop={canDrop} disabled={disabled} itemCount={() => count ?? 1}>
      <DragDropItem value="report" data-testid="item">
        <button type="button">Rapor</button>
      </DragDropItem>
      <DragDropTarget value="archive" data-testid="archive">
        <span data-testid="archive-name">Arşiv</span>
      </DragDropTarget>
      <DragDropTarget value="drafts" data-testid="drafts">
        Taslaklar
      </DragDropTarget>
    </DragDrop>
  );
}

async function press() {
  fireEvent.pointerDown(item(), { ...pointer, clientX: 10, clientY: 10 });
  await act(settle);
}

async function moveOver(el: Element | null, x = 60) {
  under = el;
  fireEvent.pointerMove(document, { ...pointer, clientX: x, clientY: 40 });
  await act(settle);
}

async function release() {
  fireEvent.pointerUp(document, { ...pointer, buttons: 0, clientX: 60, clientY: 40 });
  await act(settle);
}

const preview = () => document.querySelector('[data-drag-preview]');
/** The item itself: its copy carries the same test id while it is dragged. */
function item() {
  const el = document.querySelector<HTMLElement>('[data-testid="item"]:not([data-drag-preview])');
  if (!el) throw new Error('No item');
  return el;
}

describe('DragDrop', () => {
  it('drops an item on the target under the pointer', async () => {
    const onDrop = vi.fn();
    render(<Example onDrop={onDrop} />);

    await press();
    // Inside the target counts: the pointer is over a child of it.
    await moveOver(screen.getByTestId('archive-name'));

    expect(item()).toHaveAttribute('data-dragging');
    expect(screen.getByTestId('archive')).toHaveAttribute('data-over');
    expect(screen.getByTestId('drafts')).not.toHaveAttribute('data-over');
    expect(preview()).not.toBeNull();

    await moveOver(screen.getByTestId('drafts'), 80);
    expect(screen.getByTestId('archive')).not.toHaveAttribute('data-over');
    expect(screen.getByTestId('drafts')).toHaveAttribute('data-over');

    await release();
    expect(onDrop).toHaveBeenCalledExactlyOnceWith({ item: 'report', target: 'drafts' });
    expect(item()).not.toHaveAttribute('data-dragging');
    expect(screen.getByTestId('drafts')).not.toHaveAttribute('data-over');
    expect(preview()).toBeNull();
  });

  it('drops nothing away from a target', async () => {
    const onDrop = vi.fn();
    render(<Example onDrop={onDrop} />);

    await press();
    await moveOver(document.body);
    await release();

    expect(onDrop).not.toHaveBeenCalled();
    expect(preview()).toBeNull();
  });

  it('skips a target that does not take the item', async () => {
    const onDrop = vi.fn();
    render(<Example onDrop={onDrop} canDrop={(_item, target) => target !== 'archive'} />);

    await press();
    await moveOver(screen.getByTestId('archive'));
    expect(screen.getByTestId('archive')).not.toHaveAttribute('data-over');
    await release();

    expect(onDrop).not.toHaveBeenCalled();
  });

  it('lets go without dropping on Escape', async () => {
    const onDrop = vi.fn();
    render(<Example onDrop={onDrop} />);

    await press();
    await moveOver(screen.getByTestId('archive'));
    fireEvent.keyDown(document, { key: 'Escape' });
    await act(settle);

    expect(screen.getByTestId('archive')).not.toHaveAttribute('data-over');
    expect(preview()).toBeNull();
    await release();
    expect(onDrop).not.toHaveBeenCalled();
  });

  it('keeps a press that does not move a click', async () => {
    const onDrop = vi.fn();
    render(<Example onDrop={onDrop} />);

    await press();
    under = screen.getByTestId('archive');
    await release();

    expect(onDrop).not.toHaveBeenCalled();
    expect(preview()).toBeNull();
  });

  it('marks the copy with how many items it stands for', async () => {
    render(<Example count={3} />);

    await press();
    await moveOver(screen.getByTestId('archive'));

    expect(preview()).toHaveAttribute('data-drag-count', '3');
    await release();
  });

  it('drags nothing while disabled', async () => {
    const onDrop = vi.fn();
    render(<Example onDrop={onDrop} disabled />);

    await press();
    await moveOver(screen.getByTestId('archive'));
    expect(preview()).toBeNull();
    await release();

    expect(onDrop).not.toHaveBeenCalled();
  });
});
