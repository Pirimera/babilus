import { describe, it, expect } from 'vitest';
import {
  formatRelativeTimeShort,
  getRelativeTimeParts,
  getDateGroup,
} from '../src/date';

const base = new Date('2026-06-22T12:00:00.000Z');
const ago = (ms: number) => new Date(base.getTime() - ms);
const ahead = (ms: number) => new Date(base.getTime() + ms);

const SECOND = 1000;
const MINUTE = 60 * SECOND;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

describe('getRelativeTimeParts', () => {
  it('reports "now" under a minute', () => {
    const now = { value: 0, unit: 'now', tense: 'past' };
    expect(getRelativeTimeParts(ago(10 * SECOND), base)).toEqual(now);
    expect(getRelativeTimeParts(ago(59 * SECOND), base)).toEqual(now);
    expect(getRelativeTimeParts(ago(60 * SECOND), base)).toMatchObject({ value: 1, unit: 'minute' });
  });

  it('resolves coarse units', () => {
    expect(getRelativeTimeParts(ago(5 * MINUTE), base)).toMatchObject({ value: 5, unit: 'minute' });
    expect(getRelativeTimeParts(ago(2 * HOUR), base)).toMatchObject({ value: 2, unit: 'hour' });
    expect(getRelativeTimeParts(ago(3 * DAY), base)).toMatchObject({ value: 3, unit: 'day' });
  });

  it('never reports zero of a unit just past a switch', () => {
    // 30 days back from 31 March is 1 March: past the day range, short of a calendar month.
    const endOfMarch = new Date(2026, 2, 31, 12);
    const startOfMarch = new Date(2026, 2, 1, 12);
    expect(getRelativeTimeParts(startOfMarch, endOfMarch)).toMatchObject({ value: 1, unit: 'month' });
    expect(formatRelativeTimeShort(ago(50 * SECOND), { baseDate: base, locale: 'tr' })).toBe('şimdi');
  });

  it('detects future tense', () => {
    expect(getRelativeTimeParts(ahead(2 * HOUR), base).tense).toBe('future');
  });
});

describe('formatRelativeTimeShort', () => {
  it('produces compact English labels by default', () => {
    expect(formatRelativeTimeShort(ago(10 * SECOND), { baseDate: base })).toBe('now');
    expect(formatRelativeTimeShort(ago(5 * MINUTE), { baseDate: base })).toBe('5 min');
    expect(formatRelativeTimeShort(ago(1 * HOUR), { baseDate: base })).toBe('1 hr');
    expect(formatRelativeTimeShort(ago(1 * DAY), { baseDate: base })).toBe('1 day');
    expect(formatRelativeTimeShort(ago(3 * DAY), { baseDate: base })).toBe('3 days');
  });

  it('formats in the given locale', () => {
    expect(formatRelativeTimeShort(ago(10 * SECOND), { baseDate: base, locale: 'tr' })).toBe('şimdi');
    expect(formatRelativeTimeShort(ago(3 * DAY), { baseDate: base, locale: 'tr' })).toBe('3 gün');
    expect(formatRelativeTimeShort(ago(5 * MINUTE), { baseDate: base, style: 'narrow' })).toBe('5m');
  });

  it('supports localized labels', () => {
    expect(
      formatRelativeTimeShort(ago(2 * HOUR), {
        baseDate: base,
        labels: { hour: (v) => `${v} sa` },
      })
    ).toBe('2 sa');
  });
});

describe('getDateGroup', () => {
  it('buckets dates into semantic keys', () => {
    expect(getDateGroup(base, base)).toBe('today');
    expect(getDateGroup(ago(1 * DAY), base)).toBe('yesterday');
    expect(getDateGroup(ago(4 * DAY), base)).toBe('this-week');
    expect(getDateGroup(ago(15 * DAY), base)).toBe('this-month');
    expect(getDateGroup(ago(90 * DAY), base)).toBe('older');
  });
});
