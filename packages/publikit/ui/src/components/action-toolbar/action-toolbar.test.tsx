import { render, screen, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Pencil, Trash, Trash2 } from 'lucide-react';
import { describe, expect, it, vi } from 'vitest';
import { ActionToolbar } from './action-toolbar';

describe('ActionToolbar', () => {
  it('gives the action toolbar a single tab stop with arrow-key movement', async () => {
    const user = userEvent.setup();
    render(
      <ActionToolbar
        items={[
          { id: 'edit', label: 'Edit', icon: Pencil, onClick: vi.fn() },
          { id: 'delete', label: 'Delete', icon: Trash, onClick: vi.fn(), variant: 'destructive' },
        ]}
      />,
    );

    await user.tab();
    expect(screen.getByRole('button', { name: 'Edit' })).toHaveFocus();

    await user.keyboard('{ArrowRight}');
    expect(screen.getByRole('button', { name: 'Delete' })).toHaveFocus();

    await user.tab();
    expect(screen.getByRole('button', { name: 'Delete' })).not.toHaveFocus();
    expect(screen.getByRole('toolbar')).toBeInTheDocument();
  });
});

describe('ActionToolbar items', () => {
  it('renders ActionToolbar clicks and external links', () => {
    const onEdit = vi.fn();
    render(
      <ActionToolbar
        items={[
          { id: 'edit', label: 'Edit', icon: Trash2, onClick: onEdit },
          {
            id: 'source',
            label: 'Source',
            icon: Trash2,
            href: 'https://example.com',
            target: '_blank',
            rel: 'noopener noreferrer',
          },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /Edit/i }));
    expect(onEdit).toHaveBeenCalled();
    expect(screen.getByRole('link', { name: /Source/i })).toHaveAttribute('href', 'https://example.com');
  });
});
