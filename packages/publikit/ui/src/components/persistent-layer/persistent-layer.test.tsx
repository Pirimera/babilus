import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { settle } from '@ui-sdk/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { PersistentLayer } from './persistent-layer';
import { Dialog, DialogContent, DialogTitle } from '../../parts/dialog';

/** jsdom does not reflect the `inert` property to the attribute, so walk the property up. */
function isInert(el: HTMLElement): boolean {
  for (let node: HTMLElement | null = el; node; node = node.parentElement) {
    if (node.inert) return true;
  }
  return false;
}

describe('PersistentLayer', () => {
  it('stays usable while a modal dialog makes the rest of the page inert', async () => {
    const user = userEvent.setup();
    const onMute = vi.fn();
    render(
      <>
        <div data-testid="page">Page</div>
        <PersistentLayer data-testid="layer">
          <button type="button" onClick={onMute}>
            Mute
          </button>
        </PersistentLayer>
        <Dialog open>
          <DialogContent>
            <DialogTitle>Edit item</DialogTitle>
          </DialogContent>
        </Dialog>
      </>,
    );
    await act(settle);

    expect(screen.getByRole('dialog', { name: 'Edit item' })).toBeInTheDocument();
    expect(isInert(screen.getByTestId('page'))).toBe(true);
    expect(isInert(screen.getByTestId('layer'))).toBe(false);

    await user.click(screen.getByRole('button', { name: 'Mute' }));
    expect(onMute).toHaveBeenCalledOnce();
  });

  it('opens as a manual popover so it can sit in the top layer', () => {
    const showPopover = vi.spyOn(HTMLElement.prototype, 'showPopover');
    render(<PersistentLayer data-testid="layer" />);
    const layer = screen.getByTestId('layer');
    expect(layer).toHaveAttribute('popover', 'manual');
    expect(showPopover.mock.contexts).toContain(layer);
    showPopover.mockRestore();
  });
});
