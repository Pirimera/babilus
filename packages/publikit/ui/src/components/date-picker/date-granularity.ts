import {
  addDays,
  addMonths,
  addWeeks,
  addYears,
  endOfMonth,
  endOfWeek,
  endOfYear,
  format,
  getMonth,
  getYear,
  isSameDay,
  isSameMonth,
  startOfMonth,
  startOfWeek,
  startOfYear,
  type Locale,
} from 'date-fns';
/** A picked range; `to` stays unset while only the start is known. */
export interface DateRange {
  from: Date | undefined;
  to?: Date;
}

export type DatePickerGranularity = 'day' | 'week' | 'month' | 'year';

export type WeekStartsOn = 0 | 1 | 2 | 3 | 4 | 5 | 6;

export interface GranularityOptions {
  locale?: Locale;
  weekStartsOn?: WeekStartsOn;
}

function shiftDate(date: Date, granularity: DatePickerGranularity, step: number): Date {
  switch (granularity) {
    case 'day':
      return addDays(date, step);
    case 'week':
      return addWeeks(date, step);
    case 'month':
      return addMonths(date, step);
    case 'year':
      return addYears(date, step);
    default: {
      const exhaustive: never = granularity;
      return exhaustive;
    }
  }
}

function endOfPeriod(
  date: Date,
  granularity: DatePickerGranularity,
  options: GranularityOptions,
): Date {
  switch (granularity) {
    case 'day':
      return date;
    case 'week':
      return endOfWeek(date, options);
    case 'month':
      return endOfMonth(date);
    case 'year':
      return endOfYear(date);
    default: {
      const exhaustive: never = granularity;
      return exhaustive;
    }
  }
}

function startOfPeriod(
  date: Date,
  granularity: DatePickerGranularity,
  options: GranularityOptions,
): Date {
  switch (granularity) {
    case 'day':
      return date;
    case 'week':
      return startOfWeek(date, options);
    case 'month':
      return startOfMonth(date);
    case 'year':
      return startOfYear(date);
    default: {
      const exhaustive: never = granularity;
      return exhaustive;
    }
  }
}

/** Expand a picked range so both ends align with whole periods. */
export function snapRangeToGranularity(
  range: DateRange | undefined,
  granularity: DatePickerGranularity,
  options: GranularityOptions = {},
): DateRange | undefined {
  if (!range?.from) return range;
  return {
    from: startOfPeriod(range.from, granularity, options),
    to: range.to ? endOfPeriod(range.to, granularity, options) : undefined,
  };
}

/** Move a single date one period forward (`step = 1`) or back (`step = -1`). */
export function shiftDateByGranularity(
  date: Date,
  granularity: DatePickerGranularity,
  step: number,
): Date {
  return shiftDate(date, granularity, step);
}

/** Move a range one period forward or back, keeping its length. */
export function shiftRangeByGranularity(
  range: DateRange,
  granularity: DatePickerGranularity,
  step: number,
  options: GranularityOptions = {},
): DateRange {
  const from = range.from ?? new Date();
  const nextFrom = shiftDate(from, granularity, step);
  const nextTo = range.to
    ? shiftDate(range.to, granularity, step)
    : endOfPeriod(nextFrom, granularity, options);
  return { from: nextFrom, to: nextTo };
}

export function formatDateByGranularity(
  date: Date,
  granularity: DatePickerGranularity,
  options: GranularityOptions = {},
): string {
  const { locale } = options;
  switch (granularity) {
    case 'day':
      return format(date, 'MMM d, yyyy', { locale });
    case 'week': {
      const weekStart = startOfWeek(date, options);
      const weekEnd = endOfWeek(date, options);
      if (getMonth(weekStart) === getMonth(weekEnd)) {
        return `${format(weekStart, 'MMM d', { locale })} - ${format(weekEnd, 'd, yyyy', { locale })}`;
      }
      return `${format(weekStart, 'MMM d', { locale })} - ${format(weekEnd, 'MMM d, yyyy', { locale })}`;
    }
    case 'month':
      return format(date, 'MMMM yyyy', { locale });
    case 'year':
      return format(date, 'yyyy', { locale });
    default: {
      const exhaustive: never = granularity;
      return exhaustive;
    }
  }
}

export function formatRangeByGranularity(
  range: DateRange,
  granularity: DatePickerGranularity,
  options: GranularityOptions = {},
): string {
  const { locale } = options;
  const { from, to } = range;
  if (!from) return '';

  switch (granularity) {
    case 'day':
      if (!to || isSameDay(from, to)) return format(from, 'MMM d, yyyy', { locale });
      if (getYear(from) !== getYear(to)) {
        return `${format(from, 'MMM d, yyyy', { locale })} - ${format(to, 'MMM d, yyyy', { locale })}`;
      }
      return `${format(from, 'MMM d', { locale })} - ${format(to, 'MMM d, yyyy', { locale })}`;
    case 'week': {
      const weekStart = startOfWeek(from, options);
      const weekEnd = endOfWeek(to ?? from, options);
      return `${format(weekStart, 'MMM d', { locale })} - ${format(weekEnd, 'MMM d, yyyy', { locale })}`;
    }
    case 'month':
      if (!to || isSameMonth(from, to)) return format(from, 'MMMM yyyy', { locale });
      if (getYear(from) === getYear(to)) {
        return `${format(from, 'MMM', { locale })} - ${format(to, 'MMM yyyy', { locale })}`;
      }
      return `${format(from, 'MMM yyyy', { locale })} - ${format(to, 'MMM yyyy', { locale })}`;
    case 'year':
      if (to && getYear(from) !== getYear(to)) {
        return `${format(from, 'yyyy', { locale })} - ${format(to, 'yyyy', { locale })}`;
      }
      return format(from, 'yyyy', { locale });
    default: {
      const exhaustive: never = granularity;
      return exhaustive;
    }
  }
}
