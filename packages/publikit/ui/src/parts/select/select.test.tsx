import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from './select';

afterEach(() => {
  cleanup();
});

function renderStatusSelect(value: string | null) {
  return render(
    <Select value={value}>
      <SelectTrigger aria-label="Status">
        <SelectValue placeholder="Select status" />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="status_backlog">Backlog</SelectItem>
        <SelectItem value="status_done">Done</SelectItem>
      </SelectContent>
    </Select>,
  );
}

describe('Select', () => {
  it('renders the selected item label in the trigger instead of the raw value', () => {
    renderStatusSelect('status_done');

    expect(screen.getByRole('combobox', { name: 'Status' })).toHaveTextContent(/^Done$/);
  });

  it('falls back to the placeholder when the value is null', () => {
    renderStatusSelect(null);

    const trigger = screen.getByRole('combobox', { name: 'Status' });
    expect(trigger).toHaveTextContent(/^Select status$/);
    expect(trigger).toHaveAttribute('data-placeholder');
  });

  it('renders the pill variant as a compact rounded trigger', () => {
    render(
      <Select value={null}>
        <SelectTrigger aria-label="Desk" variant="pill" size="default">
          <SelectValue placeholder="Desk" />
        </SelectTrigger>
      </Select>,
    );

    const trigger = screen.getByRole('combobox', { name: 'Desk' });
    expect(trigger).toHaveAttribute('data-variant', 'pill');
    expect(trigger).toHaveAttribute('data-size', 'sm');
    expect(trigger).toHaveClass('rounded-full');
  });
});
