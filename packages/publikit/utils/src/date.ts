import {
  differenceInSeconds,
  differenceInMinutes,
  differenceInHours,
  differenceInDays,
  differenceInMonths,
  differenceInYears,
} from 'date-fns';

import { numberFormatter, relativeTimeFormatter } from './intl';

/**
 * Coarse time unit used by relative-time helpers.
 */
export type RelativeTimeUnit =
  | 'now'
  | 'minute'
  | 'hour'
  | 'day'
  | 'month'
  | 'year';

/**
 * Structured, locale-agnostic representation of the distance between two dates.
 *
 * Prefer this when you need to render relative time in a specific locale — it
 * avoids parsing localized strings and lets the consumer own the labels.
 */
export interface RelativeTimeParts {
  /** Absolute magnitude in the resolved unit (0 when `unit === 'now'`). */
  value: number;
  /** Coarse unit the distance falls into. */
  unit: RelativeTimeUnit;
  /** Whether `date` is before (`past`) or after (`future`) `baseDate`. */
  tense: 'past' | 'future';
}

/**
 * Break the distance between `date` and `baseDate` into `{ value, unit, tense }`.
 *
 * The value counts whole units completed: under a minute is `now`, 119s is
 * 1 minute. Days give way to months at 30 days, which a 31-day month has not
 * completed yet, so that distance still reads as 1 month.
 *
 * Locale-agnostic and side-effect free, so it is safe in workers and scripts.
 */
export function getRelativeTimeParts(
  date: Date,
  baseDate: Date = new Date()
): RelativeTimeParts {
  const tense: RelativeTimeParts['tense'] =
    date.getTime() > baseDate.getTime() ? 'future' : 'past';

  const seconds = Math.abs(differenceInSeconds(date, baseDate));
  if (seconds < 60) return { value: 0, unit: 'now', tense };

  const minutes = Math.abs(differenceInMinutes(date, baseDate));
  if (minutes < 60) return { value: minutes, unit: 'minute', tense };

  const hours = Math.abs(differenceInHours(date, baseDate));
  if (hours < 24) return { value: hours, unit: 'hour', tense };

  const days = Math.abs(differenceInDays(date, baseDate));
  if (days < 30) return { value: days, unit: 'day', tense };

  const months = Math.abs(differenceInMonths(date, baseDate));
  if (months < 12) return { value: Math.max(1, months), unit: 'month', tense };

  const years = Math.abs(differenceInYears(date, baseDate));
  return { value: years, unit: 'year', tense };
}

/**
 * Maps {@link RelativeTimeParts} to a short label. Override any entry to
 * replace the `Intl` output for the active locale.
 */
export interface RelativeTimeShortLabels {
  now: string;
  minute: (value: number) => string;
  hour: (value: number) => string;
  day: (value: number) => string;
  month: (value: number) => string;
  year: (value: number) => string;
}

export interface RelativeTimeShortOptions {
  baseDate?: Date;
  /** BCP 47 locale for the `Intl` defaults (e.g. `'tr'`). Defaults to `'en'`. */
  locale?: string;
  /** `'short'` → "5 min", "2 hr"; `'narrow'` → "5m", "2h". Defaults to `'short'`. */
  style?: 'short' | 'narrow';
  labels?: Partial<RelativeTimeShortLabels>;
}

/**
 * Format a date as a short relative time string without a tense ("5 min",
 * "2 hr"; "5 dk.", "2 sa." in Turkish), using `Intl` for the given locale.
 *
 * Built on {@link getRelativeTimeParts} rather than regex over localized text.
 * Under a minute the result is the locale's "now".
 */
export function formatRelativeTimeShort(
  date: Date,
  options: RelativeTimeShortOptions = {}
): string {
  const { baseDate, locale = 'en', style = 'short', labels } = options;
  const { value, unit } = getRelativeTimeParts(date, baseDate);

  if (unit === 'now') {
    return labels?.now ?? relativeTimeFormatter(locale, { numeric: 'auto' }).format(0, 'second');
  }
  return (
    labels?.[unit]?.(value) ??
    numberFormatter(locale, { style: 'unit', unit, unitDisplay: style }).format(value)
  );
}

/**
 * Semantic bucket a date falls into, relative to `baseDate`.
 *
 * Returns stable, locale-agnostic keys — map them to display labels (and
 * translations) in the consuming layer.
 */
export type DateGroup =
  | 'today'
  | 'yesterday'
  | 'this-week'
  | 'this-month'
  | 'older';

/**
 * Group a date into a coarse semantic bucket by the viewer's local calendar days
 * ("today" is the local today). Both days are compared as UTC midnights of their
 * local dates, so a DST change never shifts the day count.
 */
export function getDateGroup(date: Date, baseDate: Date = new Date()): DateGroup {
  const base = new Date(baseDate);
  const target = new Date(date);

  const baseStart = Date.UTC(base.getFullYear(), base.getMonth(), base.getDate());
  const targetStart = Date.UTC(
    target.getFullYear(),
    target.getMonth(),
    target.getDate()
  );

  const diffDays = Math.floor((baseStart - targetStart) / (1000 * 60 * 60 * 24));

  if (diffDays === 0) return 'today';
  if (diffDays === 1) return 'yesterday';
  if (diffDays < 7) return 'this-week';
  if (diffDays < 30) return 'this-month';
  return 'older';
}
