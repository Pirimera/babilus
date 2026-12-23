import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { useState } from 'react';
import {
  SortableTree,
  SortableTreeHandle,
  SortableTreeRow,
  type SortableTreeMove,
  type SortableTreeRowData,
} from './sortable-tree';

afterEach(() => {
  cleanup();
});

const NAMES: Record<string, string> = { news: 'Haberler', sport: 'Spor', football: 'Futbol', culture: 'Kültür' };
const ROWS: SortableTreeRowData[] = [
  { key: 'news', depth: 0 },
  { key: 'sport', depth: 0 },
  { key: 'football', depth: 1 },
  { key: 'culture', depth: 0 },
];

function Example({
  onMove,
  disabled,
  maxDepth,
}: {
  onMove?: (move: SortableTreeMove) => void;
  disabled?: boolean;
  maxDepth?: number;
}) {
  const [rows, setRows] = useState(ROWS);
  return (
    <SortableTree
      value={rows}
      onValueChange={(next, { key, parent, index }) => {
        onMove?.({ key, parent, index });
        setRows(next);
      }}
      itemLabel={(key) => NAMES[key]}
      disabled={disabled}
      maxDepth={maxDepth}
      isItemDisabled={(key) => key === 'culture'}
    >
      {({ rows: current }) =>
        current.map((row) => (
          <SortableTreeRow key={row.key} value={row.key} data-testid="row" data-depth={row.depth}>
            <SortableTreeHandle aria-label={`Taşı ${NAMES[row.key]}`} />
            <span>{NAMES[row.key]}</span>
          </SortableTreeRow>
        ))
      }
    </SortableTree>
  );
}

const shown = () => screen.getAllByTestId('row').map((row) => `${row.dataset.depth}:${row.textContent}`);
const handle = (name: string) => screen.getByRole('button', { name: `Taşı ${name}` });
const press = (name: string, key: string) => fireEvent.keyDown(handle(name), { key });
const announced = () => document.querySelector('[data-ui-sdk-announcer]');

describe('SortableTree', () => {
  it('moves an item with everything under it and reports its new parent and place', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    press('Spor', ' ');
    expect(handle('Spor')).toHaveAttribute('aria-pressed', 'true');
    press('Spor', 'ArrowUp');
    press('Spor', ' ');

    await waitFor(() => expect(onMove).toHaveBeenCalledExactlyOnceWith({ key: 'sport', parent: null, index: 0 }));
    expect(shown()).toEqual(['0:Spor', '1:Futbol', '0:Haberler', '0:Kültür']);
  });

  it('nests an item under the row above with the arrow to the side', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    press('Spor', ' ');
    press('Spor', 'ArrowRight');
    press('Spor', ' ');

    await waitFor(() => expect(onMove).toHaveBeenCalledExactlyOnceWith({ key: 'sport', parent: 'news', index: 0 }));
    expect(shown()).toEqual(['0:Haberler', '1:Spor', '2:Futbol', '0:Kültür']);
    await waitFor(() => expect(announced()).toHaveTextContent('Dropped Spor. Level 2 in Haberler, position 1 of 1.'));
  });

  it('keeps an item and its children within maxDepth', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} maxDepth={1} />);
    await act(settle);

    press('Spor', ' ');
    press('Spor', 'ArrowRight');
    press('Spor', ' ');
    await act(settle);

    expect(onMove).not.toHaveBeenCalled();
    expect(shown()).toEqual(['0:Haberler', '0:Spor', '1:Futbol', '0:Kültür']);
  });

  it('puts the item back on Escape', async () => {
    const onMove = vi.fn();
    render(<Example onMove={onMove} />);
    await act(settle);

    press('Futbol', ' ');
    press('Futbol', 'ArrowLeft');
    expect(shown()).toEqual(['0:Haberler', '0:Spor', '0:Futbol', '0:Kültür']);
    press('Futbol', 'Escape');
    await act(settle);

    expect(onMove).not.toHaveBeenCalled();
    expect(shown()).toEqual(['0:Haberler', '0:Spor', '1:Futbol', '0:Kültür']);
  });

  it('picks nothing up while disabled, and never a disabled item', async () => {
    const { unmount } = render(<Example disabled />);
    await act(settle);
    press('Spor', ' ');
    expect(handle('Spor')).toHaveAttribute('aria-pressed', 'false');
    unmount();

    render(<Example />);
    await act(settle);
    press('Kültür', ' ');
    expect(handle('Kültür')).toHaveAttribute('aria-pressed', 'false');
  });
});
