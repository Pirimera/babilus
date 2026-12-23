import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { UiLabelsProvider } from '../../labels/ui-labels';
import { Toaster, toast, type ToastCustomData } from './index';

afterEach(() => {
  act(() => {
    toast.dismiss();
  });
  cleanup();
});

function renderToaster() {
  return render(
    <UiLabelsProvider labels={{ notifications: 'Bildirimler', close: 'Kapat' }}>
      <Toaster />
    </UiLabelsProvider>,
  );
}

describe('Toaster', () => {
  it('renders a typed toast with its description in a named region', async () => {
    renderToaster();
    act(() => {
      toast.success('Saved', { description: 'All changes are stored' });
    });

    const item = (await screen.findByText('Saved')).closest('[data-slot="toast"]');
    expect(item).toHaveAttribute('data-type', 'success');
    expect(screen.getByText('All changes are stored')).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Bildirimler' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Kapat' })).toBeInTheDocument();
  });

  it('runs the action and closes the toast', async () => {
    renderToaster();
    const onAction = vi.fn();
    act(() => {
      toast.error('Disconnected', { action: { label: 'Rejoin', onAction } });
    });

    fireEvent.click(await screen.findByRole('button', { name: 'Rejoin' }));

    expect(onAction).toHaveBeenCalledTimes(1);
  });

  it('updates a loading toast in place by id', async () => {
    renderToaster();
    let id = '';
    act(() => {
      id = toast.loading('Saving…');
    });
    expect((await screen.findByText('Saving…')).closest('[data-slot="toast"]')).toHaveAttribute(
      'data-type',
      'loading',
    );

    act(() => {
      toast.success('Saved', { id });
    });

    const item = (await screen.findByText('Saved')).closest('[data-slot="toast"]');
    expect(item).toHaveAttribute('data-type', 'success');
    expect(screen.queryByText('Saving…')).not.toBeInTheDocument();
    expect(screen.getAllByText('Saved')).toHaveLength(1);
  });

  it('renders custom content instead of the default parts', async () => {
    renderToaster();
    const data: ToastCustomData = { content: <button type="button">Open peek</button> };
    act(() => {
      toast({ id: 'peek-1', title: 'New message', data });
    });

    expect(await screen.findByRole('button', { name: 'Open peek' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Kapat' })).not.toBeInTheDocument();
  });
});
