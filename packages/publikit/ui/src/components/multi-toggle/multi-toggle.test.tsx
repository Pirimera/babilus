import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { MultiToggle } from './multi-toggle';

afterEach(() => {
  cleanup();
});

describe('MultiToggle', () => {
  it('toggles values in multiple selection mode', () => {
    const onValueChange = vi.fn();

    render(
      <MultiToggle
        options={[
          { value: 'video', label: 'Video' },
          { value: 'image', label: 'Image' },
        ]}
        value={['video']}
        onValueChange={onValueChange}
      />,
    );

    expect(screen.getByRole('button', { name: 'Video' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Image' })).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(screen.getByRole('button', { name: 'Image' }));

    expect(onValueChange).toHaveBeenCalledWith(['video', 'image']);
  });

  it('supports single selection with deselect', () => {
    const onValueChange = vi.fn();

    render(
      <MultiToggle
        options={[{ value: 'active', label: 'Active' }]}
        value="active"
        onValueChange={onValueChange}
        selectionMode="single"
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Active' }));

    expect(onValueChange).toHaveBeenCalledWith('');
  });

  it('replaces the value in single selection and keeps it when deselect is off', () => {
    const onValueChange = vi.fn();
    render(
      <MultiToggle
        aria-label="Status"
        options={[
          { value: 'draft', label: 'Draft' },
          { value: 'live', label: 'Live' },
        ]}
        value="draft"
        onValueChange={onValueChange}
        selectionMode="single" allowDeselect={false}
      />,
    );

    expect(screen.getByRole('group', { name: 'Status' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Draft' }));
    expect(onValueChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Live' }));
    expect(onValueChange).toHaveBeenCalledWith('live');
  });

  it('keeps one tab stop and moves with arrow keys', async () => {
    render(
      <MultiToggle
        options={[
          { value: 'a', label: 'A' },
          { value: 'b', label: 'B' },
        ]}
        value={[]}
        onValueChange={vi.fn()}
      />,
    );
    await act(settle);

    const [first, second] = screen.getAllByRole('button');
    expect(first).toHaveAttribute('tabindex', '0');
    expect(second).toHaveAttribute('tabindex', '-1');
    first.focus();
    fireEvent.keyDown(first, { key: 'ArrowRight' });
    expect(second).toHaveFocus();
  });

  it('renders string icons and badges', () => {
    render(
      <MultiToggle
        options={[{ value: 'feed', label: 'Feed', icon: '*', badge: 3 }]}
        value={[]}
        onValueChange={vi.fn()}
      />,
    );

    expect(screen.getByText('*')).toBeInTheDocument();
    expect(screen.getByText('3')).toBeInTheDocument();
  });
});
