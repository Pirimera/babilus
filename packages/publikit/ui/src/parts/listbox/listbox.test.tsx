import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { Folder } from 'lucide-react';
import {
  Listbox,
  ListboxGroup,
  ListboxGroupLabel,
  ListboxItem,
  ListboxItemIcon,
  ListboxItemIndicator,
  ListboxSeparator,
} from './listbox';

afterEach(() => {
  cleanup();
});

function Files({ onValueChange }: { onValueChange?: (value: string | null) => void }) {
  return (
    <Listbox aria-label="Dosyalar" activation="manual" defaultValue="rapor" onValueChange={onValueChange}>
      <ListboxGroup>
        <ListboxGroupLabel>Klasörler</ListboxGroupLabel>
        <ListboxItem value="arsiv">
          <ListboxItemIcon>
            <Folder />
          </ListboxItemIcon>
          Arşiv
        </ListboxItem>
      </ListboxGroup>
      <ListboxSeparator />
      <ListboxItem value="rapor">
        Rapor.pdf
        <ListboxItemIndicator />
      </ListboxItem>
      <ListboxItem value="logo" disabled>
        Logo.png
      </ListboxItem>
    </Listbox>
  );
}

describe('Listbox', () => {
  it('is one tab stop of options with the selection marked', async () => {
    render(<Files />);
    await act(settle);

    expect(screen.getByRole('listbox', { name: 'Dosyalar' })).toBeInTheDocument();
    const selected = screen.getByRole('option', { name: 'Rapor.pdf' });
    expect(selected).toHaveAttribute('aria-selected', 'true');
    expect(selected).toHaveAttribute('data-selected');
    expect(selected.querySelector('svg')).not.toBeNull();
    expect(screen.getByRole('option', { name: 'Arşiv' })).toHaveAttribute('tabindex', '-1');
    expect(selected).toHaveAttribute('tabindex', '0');
    expect(screen.getByRole('option', { name: 'Logo.png' })).toHaveAttribute('aria-disabled', 'true');
  });

  it('only moves focus on arrows with manual activation, and selects on Enter', async () => {
    const onValueChange = vi.fn();
    render(<Files onValueChange={onValueChange} />);
    await act(settle);

    const selected = screen.getByRole('option', { name: 'Rapor.pdf' });
    act(() => selected.focus());
    fireEvent.keyDown(selected, { key: 'ArrowUp' });
    await act(settle);
    const folder = screen.getByRole('option', { name: 'Arşiv' });
    expect(folder).toHaveFocus();
    expect(onValueChange).not.toHaveBeenCalled();

    fireEvent.keyDown(folder, { key: 'Enter' });
    await act(settle);
    expect(onValueChange).toHaveBeenCalledWith('arsiv', expect.objectContaining({ reason: 'item-press' }));
  });
});
