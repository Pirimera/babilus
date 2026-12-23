import { describe, it, expect, vi, afterEach, beforeAll } from 'vitest';
import { act, render, screen, cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { settle } from '@ui-sdk/core/testing';
import { ExpandableDrawer } from './expandable-drawer';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogContent,
  AlertDialogTitle,
} from '../../parts/alert-dialog';

beforeAll(() => {
  // jsdom has no matchMedia; ExpandableDrawer reads it through useIsMobile.
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
});

afterEach(() => {
  cleanup();
});

function Confirm({ onConfirm }: { onConfirm: () => void }) {
  return (
    <AlertDialog open>
      <AlertDialogContent>
        <AlertDialogTitle>Delete?</AlertDialogTitle>
        <AlertDialogAction onClick={onConfirm}>Confirm</AlertDialogAction>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function renderDrawer(placement: 'inside' | 'sibling') {
  const onOpenChange = vi.fn();
  const onConfirm = vi.fn();
  render(
    <>
      <ExpandableDrawer
        open
        onOpenChange={onOpenChange}
        title="Detail"
        storageKey="test-nested-dialog"
        headerEndActions={placement === 'inside' ? <Confirm onConfirm={onConfirm} /> : null}
      >
        <p>Body</p>
      </ExpandableDrawer>
      {placement === 'sibling' ? <Confirm onConfirm={onConfirm} /> : null}
    </>,
  );
  return { onOpenChange, onConfirm };
}

describe('ExpandableDrawer with a confirm dialog', () => {
  it('keeps the drawer open when a dialog nested inside it is confirmed', async () => {
    const { onOpenChange, onConfirm } = renderDrawer('inside');

    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));

    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it('keeps the drawer open when a sibling dialog above it is confirmed', async () => {
    const { onOpenChange, onConfirm } = renderDrawer('sibling');

    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));

    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onOpenChange).not.toHaveBeenCalledWith(false, expect.anything());
  });

  it('closes on a press on the page outside the drawer', async () => {
    const onOpenChange = vi.fn();
    render(
      <>
        <button type="button">Page</button>
        <ExpandableDrawer open onOpenChange={onOpenChange} title="Detail" storageKey="test-outside">
          <p>Body</p>
        </ExpandableDrawer>
      </>,
    );

    await userEvent.click(screen.getByRole('button', { name: 'Page' }));
    await act(settle);

    expect(onOpenChange).toHaveBeenCalledWith(false, expect.objectContaining({ reason: 'outside-press' }));
  });
});
