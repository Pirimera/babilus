import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Calendar } from './calendar';

function dayCell(day: number): HTMLElement {
  const cell = screen
    .getAllByRole('gridcell')
    .find((node) => node.textContent === String(day) && !node.hasAttribute('data-outside'));
  if (!cell) throw new Error(`No in-month cell for day ${day}`);
  return cell;
}

describe('Calendar', () => {
  it('applies per-day classes from ISO day state', () => {
    render(
      <Calendar
        mode="single"
        defaultMonth="2026-10"
        dayClassName={(day) => (day.date === '2026-10-15' ? 'has-items' : undefined)}
      />,
    );
    expect(dayCell(15)).toHaveClass('has-items');
    expect(dayCell(16)).not.toHaveClass('has-items');
  });
});
