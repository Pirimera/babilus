import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { useState } from 'react';
import {
  SortableLists,
  SortableListsGroup,
  SortableListsHandle,
  SortableListsItem,
  SortableListsTarget,
  type SortableListsMove,
  type SortableListsValue,
} from './sortable-lists';

const NAMES: Record<string, string> = {
  layers: 'Katmanlar',
  header: 'Üst bilgi',
  footer: 'Alt bilgi',
  title: 'Başlık',
  photo: 'Fotoğraf',
  logo: 'Logo',
};
const GROUPS = ['header', 'footer'];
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

function Row({ id }: { id: string }) {
  return (
    <SortableListsItem value={id} data-testid={`item-${id}`}>
      <SortableListsHandle aria-label={`Taşı ${NAMES[id]}`} />
      <span>{NAMES[id]}</span>
    </SortableListsItem>
  );
}

/** Layers with two groups: Header's list is nested under its row, Footer is collapsed. */
function Example({
  onMove,
  onTargetDrop,
  disabled,
}: {
  onMove?: (move: SortableListsMove) => void;
  onTargetDrop?: (drop: { key: string; target: string }) => void;
  disabled?: boolean;
}) {
  const [value, setValue] = useState<SortableListsValue>({
    layers: ['title', 'header', 'photo', 'footer'],
    header: ['logo'],
  });
  return (
    <SortableLists
      value={value}
      onValueChange={(next, { key, from, to, index }) => {
        onMove?.({ key, from, to, index });
        setValue(next);
      }}
      onTargetDrop={onTargetDrop}
      accepts={(key, list) => list === 'layers' || !GROUPS.includes(key)}
      itemLabel={(key) => NAMES[key]}
      listLabel={(list) => NAMES[list]}
      disabled={disabled}
    >
      {({ lists }) => (
        <SortableListsGroup value="layers" data-testid="list-layers">
          {(lists.layers ?? []).map((id) =>
            id === 'header' ? (
              <div key={id}>
                <Row id={id} />
                <SortableListsGroup value="header" data-testid="list-header">
                  {(lists.header ?? []).map((child) => (
                    <Row key={child} id={child} />
                  ))}
                </SortableListsGroup>
              </div>
            ) : id === 'footer' ? (
              <SortableListsTarget key={id} value="footer" data-testid="target-footer">
                <Row id={id} />
              </SortableListsTarget>
            ) : (
              <Row key={id} id={id} />
            ),
          )}
        </SortableListsGroup>
      )}
    </SortableLists>
  );
}

const inList = (list: string) =>
  [...screen.getByTestId(`list-${list}`).querySelectorAll('[data-slot="sortable-lists-item"]')]
    .filter((item) => item.closest('[data-slot="sortable-lists-list"]') === screen.getByTestId(`list-${list}`))
    .map((item) => item.textContent);
const handle = (name: string) => screen.getByRole('button', { name: `Taşı ${name}` });
const press = (name: string, key: string) => fireEvent.keyDown(handle(name), { key });
const announced = () => document.querySelector('[data-ui-sdk-announcer]');
const preview = () => document.querySelector('[data-drag-preview]');

async function dragOver(name: string, el: Element) {
  fireEvent.pointerDown(handle(name), { ...pointer, clientX: 10, clientY: 10 });
  await act(settle);
  under = el;
  fireEvent.pointerMove(document, { ...pointer, clientX: 60, clientY: 40 });
  await act(settle);
}

async function release() {
  fireEvent.pointerUp(document, { ...pointer, buttons: 0, clientX: 60, clientY: 40 });
  await act(settle);
}

describe('SortableLists', () => {
  it('moves an item within its list with the keyboard', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    press('Fotoğraf', ' ');
    expect(handle('Fotoğraf')).toHaveAttribute('aria-pressed', 'true');
    press('Fotoğraf', 'ArrowUp');
    press('Fotoğraf', ' ');

    await waitFor(() =>
      expect(onMove).toHaveBeenCalledExactlyOnceWith({ key: 'photo', from: 'layers', to: 'layers', index: 1 }),
    );
    expect(inList('layers')).toEqual(['Başlık', 'Fotoğraf', 'Üst bilgi', 'Alt bilgi']);
    await waitFor(() => expect(announced()).toHaveTextContent('Dropped Fotoğraf. Katmanlar, position 2 of 4.'));
  });

  it('takes an item to the next list with the arrow to the side', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    press('Başlık', ' ');
    press('Başlık', 'ArrowRight');
    press('Başlık', ' ');

    await waitFor(() =>
      expect(onMove).toHaveBeenCalledExactlyOnceWith({ key: 'title', from: 'layers', to: 'header', index: 0 }),
    );
    expect(inList('header')).toEqual(['Başlık', 'Logo']);
  });

  it('keeps an item out of a list that does not take it', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    press('Alt bilgi', ' ');
    press('Alt bilgi', 'ArrowRight');
    press('Alt bilgi', ' ');
    await act(settle);

    expect(onMove).not.toHaveBeenCalled();
    expect(inList('header')).toEqual(['Logo']);
  });

  it('puts the item back on Escape', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    press('Logo', ' ');
    press('Logo', 'ArrowLeft');
    expect(inList('header')).toEqual([]);
    press('Logo', 'Escape');
    await act(settle);

    expect(onMove).not.toHaveBeenCalled();
    expect(inList('header')).toEqual(['Logo']);
  });

  it('drags an item into the list inside the one around it', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    // The nested list is inside the outer one: the innermost wins.
    await dragOver('Fotoğraf', screen.getByTestId('list-header'));
    expect(preview()).not.toBeNull();
    // The item itself, not the copy that follows the pointer.
    expect(document.querySelector('[data-testid="item-photo"]:not([data-drag-preview])')).toHaveAttribute('data-dragging');
    expect(screen.getByTestId('list-header')).toHaveAttribute('data-over');
    await release();

    await waitFor(() =>
      expect(onMove).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ key: 'photo', from: 'layers', to: 'header' })),
    );
    expect(preview()).toBeNull();
    expect(inList('layers')).toEqual(['Başlık', 'Üst bilgi', 'Alt bilgi']);
  });

  it('leaves a dragged item in the outer list when the inner one does not take it', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    await dragOver('Alt bilgi', screen.getByTestId('list-header'));
    expect(screen.getByTestId('list-header')).not.toHaveAttribute('data-over');
    await release();

    expect(inList('header')).toEqual(['Logo']);
    expect(onMove.mock.calls.every(([move]) => (move as SortableListsMove).to === 'layers')).toBe(true);
  });

  it('reports a drop on a target and leaves the lists alone', async () => {
    const onMove = vi.fn();
    const onTargetDrop = vi.fn();
    render(<Example onMove={onMove} onTargetDrop={onTargetDrop} />);
    await act(settle);

    await dragOver('Başlık', screen.getByTestId('item-footer'));
    expect(screen.getByTestId('target-footer')).toHaveAttribute('data-over');
    await release();

    expect(onTargetDrop).toHaveBeenCalledExactlyOnceWith({ key: 'title', target: 'footer' });
    expect(onMove).not.toHaveBeenCalled();
    expect(inList('layers')).toEqual(['Başlık', 'Üst bilgi', 'Fotoğraf', 'Alt bilgi']);
    expect(screen.getByTestId('target-footer')).not.toHaveAttribute('data-over');
  });

  it('lets go without moving on Escape during a drag', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    await dragOver('Fotoğraf', screen.getByTestId('list-header'));
    fireEvent.keyDown(document, { key: 'Escape' });
    await act(settle);
    await release();

    expect(onMove).not.toHaveBeenCalled();
    expect(preview()).toBeNull();
    expect(inList('layers')).toEqual(['Başlık', 'Üst bilgi', 'Fotoğraf', 'Alt bilgi']);
  });

  it('picks nothing up while disabled', async () => {
    render(<Example disabled />);
    await act(settle);

    press('Başlık', ' ');
    expect(handle('Başlık')).toHaveAttribute('aria-pressed', 'false');
    await dragOver('Başlık', screen.getByTestId('list-header'));
    expect(preview()).toBeNull();
    await release();
  });

  it('keeps a fixed list in its order and gives an item back its place', async () => {
    const onMove = vi.fn();
    function Pool() {
      const [value, setValue] = useState<SortableListsValue>({ pool: ['title', 'photo', 'logo'], layers: [] });
      return (
        <SortableLists
          value={value}
          onValueChange={(next, { key, from, to, index }) => {
            onMove({ key, from, to, index });
            setValue(next);
          }}
          isListFixed={(list) => list === 'pool'}
        >
          {({ lists }) =>
            ['pool', 'layers'].map((list) => (
              <SortableListsGroup key={list} value={list} data-testid={`list-${list}`}>
                {(lists[list] ?? []).map((id) => (
                  <Row key={id} id={id} />
                ))}
              </SortableListsGroup>
            ))
          }
        </SortableLists>
      );
    }
    render(<Pool />);
    await act(settle);

    // Down does nothing in the pool.
    press('Başlık', ' ');
    press('Başlık', 'ArrowDown');
    expect(inList('pool')).toEqual(['Başlık', 'Fotoğraf', 'Logo']);
    press('Başlık', 'Escape');

    // Out and back: Photo returns to the middle, not to where it came in.
    press('Fotoğraf', ' ');
    press('Fotoğraf', 'ArrowRight');
    expect(inList('layers')).toEqual(['Fotoğraf']);
    press('Fotoğraf', 'ArrowLeft');
    expect(inList('pool')).toEqual(['Başlık', 'Fotoğraf', 'Logo']);
    press('Fotoğraf', ' ');
    await act(settle);
    expect(onMove).not.toHaveBeenCalled();

    press('Logo', ' ');
    press('Logo', 'ArrowRight');
    press('Logo', ' ');
    await waitFor(() =>
      expect(onMove).toHaveBeenCalledExactlyOnceWith({ key: 'logo', from: 'pool', to: 'layers', index: 0 }),
    );
  });
});
