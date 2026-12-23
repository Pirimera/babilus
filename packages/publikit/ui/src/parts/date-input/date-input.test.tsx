import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { DateInput } from './date-input';
import { TimeInput } from '../time-input';

describe('DateInput and TimeInput', () => {
  it('submits the ISO date a native input would', () => {
    render(
      <form aria-label="Booking">
        <DateInput name="start" defaultValue="2026-11-02" locale="en-GB" aria-label="Start" />
        <DateInput name="depart" granularity="minute" defaultValue="2026-11-02T14:30" locale="en-GB" aria-label="Depart" />
        <TimeInput name="at" defaultValue="09:30" locale="en-GB" aria-label="At" />
      </form>,
    );
    const data = new FormData(screen.getByRole<HTMLFormElement>('form', { name: 'Booking' }));
    expect(data.get('start')).toBe('2026-11-02');
    expect(data.get('depart')).toBe('2026-11-02T14:30');
    expect(data.get('at')).toBe('09:30');
  });

  it('orders the parts by locale', () => {
    render(<DateInput defaultValue="2026-11-02" locale="en-GB" aria-label="Start" />);
    const parts = screen.getAllByRole('spinbutton').map((part) => (part as HTMLInputElement).value);
    expect(parts).toEqual(['02', '11', '2026']);
  });
});
