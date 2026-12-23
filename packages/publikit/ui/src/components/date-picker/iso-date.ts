import { format, parseISO } from 'date-fns';

/** A calendar date as UI SDK reads and writes it, like `"2026-10-27"`. */
export type ISODate = string;

/** The local calendar date of `date`. */
export function toISODate(date: Date): ISODate {
  return format(date, 'yyyy-MM-dd');
}

/** Local midnight of an ISO date. */
export function fromISODate(value: ISODate): Date {
  return parseISO(value);
}

/** The month of a date, like `"2026-10"`, as UI SDK calendars take it. */
export function toISOMonth(date: Date): string {
  return format(date, 'yyyy-MM');
}
