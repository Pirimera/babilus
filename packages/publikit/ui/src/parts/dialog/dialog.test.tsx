import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { settle } from '@ui-sdk/core/testing';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { UiLabelsProvider } from '../../labels/ui-labels';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '../alert-dialog';
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from './dialog';

describe('Dialog', () => {
  it('opens named by its title, closes from the labelled close button and Escape', async () => {
    const user = userEvent.setup();
    const onOpenChange = vi.fn();
    render(
      <UiLabelsProvider labels={{ close: 'Kapat' }}>
        <Dialog onOpenChange={onOpenChange}>
          <DialogTrigger>Edit</DialogTrigger>
          <DialogContent>
            <DialogTitle>Edit item</DialogTitle>
            <DialogDescription>Change the name.</DialogDescription>
          </DialogContent>
        </Dialog>
      </UiLabelsProvider>,
    );

    await user.click(screen.getByRole('button', { name: 'Edit' }));
    await act(settle);
    const dialog = screen.getByRole('dialog', { name: 'Edit item' });
    expect(dialog).toHaveAccessibleDescription('Change the name.');

    await user.click(screen.getByRole('button', { name: 'Kapat' }));
    await act(settle);
    expect(onOpenChange).toHaveBeenLastCalledWith(false, expect.objectContaining({ reason: 'close-press' }));
    expect(screen.queryByRole('dialog')).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Edit' }));
    await act(settle);
    await user.keyboard('{Escape}');
    await act(settle);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('renders without a close button when showCloseButton is false', async () => {
    render(
      <Dialog defaultOpen>
        <DialogContent showCloseButton={false}>
          <DialogTitle>Plain</DialogTitle>
        </DialogContent>
      </Dialog>,
    );
    await act(settle);
    expect(screen.getByRole('dialog', { name: 'Plain' })).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });
});

function Confirm({ keepOpen, onConfirm }: { keepOpen?: boolean; onConfirm: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <AlertDialogTrigger>Delete</AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Delete item?</AlertDialogTitle>
        <AlertDialogDescription>This cannot be undone.</AlertDialogDescription>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            onClick={(event) => {
              if (keepOpen) event.preventDefault();
              onConfirm();
            }}
          >
            Confirm
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

describe('AlertDialog', () => {
  it('starts on Cancel and closes after the action runs', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(<Confirm onConfirm={onConfirm} />);

    await user.click(screen.getByRole('button', { name: 'Delete' }));
    await act(settle);
    expect(screen.getByRole('alertdialog', { name: 'Delete item?' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus();

    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    await act(settle);
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('stays open when the action calls preventDefault', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(<Confirm keepOpen onConfirm={onConfirm} />);

    await user.click(screen.getByRole('button', { name: 'Delete' }));
    await act(settle);
    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    await act(settle);
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('alertdialog', { name: 'Delete item?' })).toBeInTheDocument();
  });
});
