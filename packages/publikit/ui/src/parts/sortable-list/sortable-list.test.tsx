import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { useState } from 'react';
import { UiLabelsProvider } from '../../labels/ui-labels';
import { SortableList, SortableListHandle, SortableListItem } from './sortable-list';

afterEach(() => {
  cleanup();
});

const NAMES: Record<string, string> = { a: 'Haberler', b: 'Takvim', c: 'Dosyalar' };

function Example({ onChange, disabled }: { onChange?: (order: string[], reason: string) => void; disabled?: boolean }) {
  const [order, setOrder] = useState(['a', 'b', 'c']);
  return (
    <SortableList
      value={order}
      onValueChange={(next, details) => {
        onChange?.(next, details.reason);
        setOrder(next);
      }}
      itemLabel={(key) => `${NAMES[key]} uygulaması`}
      disabled={disabled}
      aria-label="Uygulamalar"
    >
      {({ order: current }) =>
        current.map((key) => (
          <SortableListItem key={key} value={key}>
            <SortableListHandle aria-label={`Taşı ${NAMES[key]}`} />
            <span>{NAMES[key]}</span>
          </SortableListItem>
        ))
      }
    </SortableList>
  );
}

const shown = () => screen.getAllByRole('listitem').map((item) => item.textContent);
const handle = (name: string) => screen.getByRole('button', { name: `Taşı ${name}` });
const announced = () => document.querySelector('[data-ui-sdk-announcer]');

describe('SortableList', () => {
  it('moves an item with the keyboard and reports the new order on drop', async () => {
    const onChange = vi.fn();
    render(<Example onChange={onChange} />);
    await act(settle);

    act(() => handle('Haberler').focus());
    fireEvent.keyDown(handle('Haberler'), { key: ' ' });
    await act(settle);
    expect(screen.getAllByRole('listitem')[0]).toHaveAttribute('data-grabbed');
    expect(handle('Haberler')).toHaveAttribute('aria-pressed', 'true');

    fireEvent.keyDown(handle('Haberler'), { key: 'ArrowDown' });
    await act(settle);
    expect(shown()).toEqual(['Takvim', 'Haberler', 'Dosyalar']);
    expect(onChange).not.toHaveBeenCalled();
    expect(handle('Haberler')).toHaveFocus();

    fireEvent.keyDown(handle('Haberler'), { key: 'Enter' });
    await act(settle);
    expect(onChange).toHaveBeenCalledExactlyOnceWith(['b', 'a', 'c'], 'move-key');
    expect(screen.getAllByRole('listitem')[1]).not.toHaveAttribute('data-grabbed');
  });

  it('keeps the moved item in view, as a list that scrolls needs', async () => {
    render(<Example />);
    await act(settle);
    const scrolled = vi.fn();
    act(() => handle('Haberler').focus());
    handle('Haberler').scrollIntoView = scrolled;

    fireEvent.keyDown(handle('Haberler'), { key: ' ' });
    fireEvent.keyDown(handle('Haberler'), { key: 'End' });
    await act(settle);

    expect(scrolled).toHaveBeenLastCalledWith({ block: 'nearest', inline: 'nearest' });
  });

  it('puts the item back on Escape', async () => {
    const onChange = vi.fn();
    render(<Example onChange={onChange} />);
    await act(settle);

    act(() => handle('Dosyalar').focus());
    fireEvent.keyDown(handle('Dosyalar'), { key: 'Enter' });
    fireEvent.keyDown(handle('Dosyalar'), { key: 'Home' });
    await act(settle);
    expect(shown()).toEqual(['Dosyalar', 'Haberler', 'Takvim']);

    fireEvent.keyDown(handle('Dosyalar'), { key: 'Escape' });
    await act(settle);
    expect(shown()).toEqual(['Haberler', 'Takvim', 'Dosyalar']);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('does not pick an item up while disabled', async () => {
    render(<Example disabled />);
    await act(settle);

    act(() => handle('Haberler').focus());
    fireEvent.keyDown(handle('Haberler'), { key: ' ' });
    fireEvent.keyDown(handle('Haberler'), { key: 'ArrowDown' });
    await act(settle);
    expect(shown()).toEqual(['Haberler', 'Takvim', 'Dosyalar']);
    expect(handle('Haberler')).toHaveAttribute('aria-pressed', 'false');
  });

  it('describes each handle with the instructions and announces steps with the base labels', async () => {
    render(
      <UiLabelsProvider
        labels={{
          sortableInstructions: 'Almak için Boşluk tuşuna basın.',
          sortableDropped: (label, position, total) => `${label} bırakıldı: ${position} / ${total}`,
        }}
      >
        <Example />
      </UiLabelsProvider>,
    );
    await act(settle);

    expect(handle('Takvim')).toHaveAccessibleDescription('Almak için Boşluk tuşuna basın.');

    act(() => handle('Takvim').focus());
    fireEvent.keyDown(handle('Takvim'), { key: ' ' });
    fireEvent.keyDown(handle('Takvim'), { key: 'ArrowDown' });
    fireEvent.keyDown(handle('Takvim'), { key: ' ' });
    await act(settle);
    await waitFor(() => expect(announced()).toHaveTextContent('Takvim uygulaması bırakıldı: 3 / 3'));
  });

  it('picks up and drops on a click without a pointer, as a screen reader sends it', async () => {
    const onChange = vi.fn();
    render(<Example onChange={onChange} />);
    await act(settle);

    fireEvent.click(handle('Haberler'), { detail: 0 });
    await act(settle);
    expect(handle('Haberler')).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(handle('Haberler'), { detail: 1 });
    await act(settle);
    expect(handle('Haberler')).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(handle('Haberler'), { detail: 0 });
    await act(settle);
    expect(handle('Haberler')).toHaveAttribute('aria-pressed', 'false');
    expect(onChange).not.toHaveBeenCalled();
  });
});
