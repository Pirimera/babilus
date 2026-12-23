import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { UiLabelsProvider } from './ui-labels';
import { Dialog, DialogContent, DialogTitle } from '../parts/dialog';

afterEach(() => {
  cleanup();
});

function OpenDialog({ closeButtonLabel }: { closeButtonLabel?: string }) {
  return (
    <Dialog open>
      <DialogContent closeButtonLabel={closeButtonLabel}>
        <DialogTitle>Title</DialogTitle>
      </DialogContent>
    </Dialog>
  );
}

describe('UiLabelsProvider', () => {
  it('gives the dialog close button the host label', () => {
    render(
      <UiLabelsProvider labels={{ close: 'Kapat' }}>
        <OpenDialog />
      </UiLabelsProvider>,
    );
    expect(screen.getByRole('button', { name: 'Kapat' })).toBeInTheDocument();
  });

  it('lets an explicit label win over the host default', () => {
    render(
      <UiLabelsProvider labels={{ close: 'Kapat' }}>
        <OpenDialog closeButtonLabel="Close details" />
      </UiLabelsProvider>,
    );
    expect(screen.getByRole('button', { name: 'Close details' })).toBeInTheDocument();
  });

  it('keeps the English default without a provider', () => {
    render(<OpenDialog />);
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument();
  });
});
