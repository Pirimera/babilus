import { describe, expect, it, vi, afterEach } from 'vitest';
import { fireEvent, render, screen, within, cleanup } from '@testing-library/react';
import { Copy, Trash2 } from 'lucide-react';
import { ItemActions } from './item-actions';

afterEach(() => {
  cleanup();
});

describe('ItemActions', () => {
  it('is a named toolbar whose buttons run with the item', () => {
    const onCopy = vi.fn();
    render(
      <>
        <ItemActions
          item={{ id: '7' }}
          labels={{ toolbar: 'Story actions' }}
          actions={[
            { id: 'copy', label: 'Copy', icon: Copy, onAction: onCopy },
            { id: 'delete', label: 'Delete', icon: Trash2, onAction: vi.fn(), disabled: true },
          ]}
        />
      </>,
    );
    const toolbar = screen.getByRole('toolbar', { name: 'Story actions' });
    fireEvent.click(within(toolbar).getByRole('button', { name: 'Copy' }));
    expect(onCopy).toHaveBeenCalledWith({ id: '7' });
    expect(within(toolbar).getByRole('button', { name: 'Delete' })).toHaveAttribute('aria-disabled', 'true');
  });
});

describe('ItemActions overflow menu', () => {
  it('runs a dropdown action with the item', async () => {
    const onAction = vi.fn();
    render(
      <ItemActions
        item={{ id: 'a' }}
        labels={{ more: 'More actions' }}
        actions={[{ id: 'archive', label: 'Archive', onAction }]}
        displayMode="dropdown"
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Archive' }));

    expect(onAction).toHaveBeenCalledWith({ id: 'a' });
  });
});

describe('ItemActions labels', () => {
  it('runs ItemActions and names the overflow menu', () => {
    const onAction = vi.fn();
    render(
      <div>
        <ItemActions
          item={{ id: '1' }}
          actions={[{ id: 'delete', label: 'Delete', icon: Trash2, onAction }]}
          showOnHover={false}
        />
        <ItemActions
          item={{ id: '1' }}
          actions={[{ id: 'delete', label: 'Delete', icon: Trash2, onAction }]}
          displayMode="dropdown"
          labels={{ more: 'More actions' }}
        />
      </div>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(onAction).toHaveBeenCalledWith({ id: '1' });
    expect(screen.getByRole('button', { name: 'More actions' })).toBeTruthy();
  });
});
