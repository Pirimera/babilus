import { act, render, screen, cleanup, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { settle } from '@ui-sdk/core/testing';
import { tr } from 'date-fns/locale';
import { describe, expect, it, vi, afterEach } from 'vitest';
import { UiLabelsProvider } from '../../labels/ui-labels';
import { DatePicker } from './date-picker';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function dayCell(day: number): HTMLElement {
  const cell = screen
    .getAllByRole('gridcell')
    .find((node) => node.textContent === String(day) && !node.hasAttribute('data-outside'));
  if (!cell) throw new Error(`No in-month cell for day ${day}`);
  return cell;
}

async function openPicker(name: string | RegExp) {
  await userEvent.click(screen.getByRole('button', { name }));
  await act(settle);
}

describe('DatePicker', () => {
  it('names the trigger from host labels and returns a local Date', async () => {
    const onChange = vi.fn();
    render(
      <UiLabelsProvider labels={{ chooseDate: 'Tarih seçin' }}>
        <DatePicker value={new Date(2026, 9, 1)} onChange={onChange} locale={tr} />
      </UiLabelsProvider>,
    );
    await openPicker(/^Tarih seçin, /);
    await userEvent.click(dayCell(15));
    expect(onChange).toHaveBeenCalledWith(new Date(2026, 9, 15));
  });

  it('blocks days before min', async () => {
    const onChange = vi.fn();
    render(<DatePicker value={new Date(2026, 9, 20)} min={new Date(2026, 9, 10)} onChange={onChange} />);
    await openPicker(/^Choose date, /);
    expect(dayCell(9)).toHaveAttribute('data-disabled');
    expect(dayCell(10)).not.toHaveAttribute('data-disabled');
    await userEvent.click(dayCell(9));
    expect(onChange).not.toHaveBeenCalled();
  });

  it('keeps a custom trigger element and its content', () => {
    render(
      <DatePicker value={undefined} onChange={vi.fn()}>
        <button type="button" data-testid="custom">
          Pick it
        </button>
      </DatePicker>,
    );
    const trigger = screen.getByTestId('custom');
    expect(trigger).toHaveTextContent('Pick it');
    expect(trigger).toHaveAccessibleName('Choose date');
  });

  it('selects a range as from/to Dates', async () => {
    const onChange = vi.fn();
    render(
      <DatePicker
        mode="range"
        value={{ from: new Date(2026, 9, 1), to: new Date(2026, 9, 2) }}
        numberOfMonths={1}
        onChange={onChange}
      />,
    );
    await openPicker(/^Choose dates, /);
    await userEvent.click(dayCell(5));
    await userEvent.click(dayCell(8));
    expect(onChange).toHaveBeenLastCalledWith({ from: new Date(2026, 9, 5), to: new Date(2026, 9, 8) });
  });
});

describe('DatePicker navigation', () => {
  it('shifts a single date by the granularity period', () => {
    const onChange = vi.fn();
    render(
      <DatePicker
        value={new Date(2026, 0, 15)}
        onChange={onChange}
        granularity="month"
        showNavigation
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(onChange).toHaveBeenCalledWith(new Date(2026, 1, 15));
  });

  it('formats the trigger per granularity', () => {
    render(<DatePicker value={new Date(2026, 4, 1)} onChange={vi.fn()} granularity="year" />);
    expect(screen.getByText('2026')).toBeInTheDocument();
  });
});
