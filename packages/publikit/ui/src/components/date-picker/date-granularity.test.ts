import { describe, expect, it } from 'vitest';
import {
  formatRangeByGranularity,
  shiftRangeByGranularity,
  snapRangeToGranularity,
} from './date-granularity';

describe('date granularity helpers', () => {
  it('snaps a range to whole months', () => {
    const snapped = snapRangeToGranularity(
      { from: new Date(2026, 2, 10), to: new Date(2026, 3, 5) },
      'month',
    );
    expect(snapped?.from).toEqual(new Date(2026, 2, 1));
    expect(snapped?.to?.getDate()).toBe(30);
  });

  it('shifts an open range by one week', () => {
    const shifted = shiftRangeByGranularity({ from: new Date(2026, 0, 5) }, 'week', -1, {
      weekStartsOn: 1,
    });
    expect(shifted.from).toEqual(new Date(2025, 11, 29));
    expect(shifted.to?.getDate()).toBe(4);
  });

  it('formats same-year month ranges compactly', () => {
    expect(
      formatRangeByGranularity(
        { from: new Date(2026, 0, 1), to: new Date(2026, 2, 31) },
        'month',
      ),
    ).toBe('Jan - Mar 2026');
  });

  it('collapses a range inside one period to that period', () => {
    expect(
      formatRangeByGranularity({ from: new Date(2026, 4, 1), to: new Date(2026, 4, 31) }, 'month'),
    ).toBe('May 2026');
    expect(
      formatRangeByGranularity({ from: new Date(2026, 4, 3), to: new Date(2026, 4, 3) }, 'day'),
    ).toBe('May 3, 2026');
    expect(
      formatRangeByGranularity({ from: new Date(2025, 11, 30), to: new Date(2026, 0, 2) }, 'day'),
    ).toBe('Dec 30, 2025 - Jan 2, 2026');
  });
});
