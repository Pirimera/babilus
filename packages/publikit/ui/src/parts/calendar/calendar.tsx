import * as React from 'react';
import {
  Calendar as CalendarPrimitive,
  CalendarDay,
  CalendarGrid,
  CalendarHeading,
  CalendarNext,
  CalendarPrevious,
  CalendarWeekday,
  CalendarWeekdays,
  CalendarWeeks,
  type CalendarDayState,
} from '@ui-sdk/react/calendar';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from '@publikit/utils';
import { useUiLabels } from '../../labels/ui-labels-context';
import { buttonVariants } from '../button';

export type {
  CalendarDayState,
  CalendarValue,
  DateMatchers,
  ISOMonth,
} from '@ui-sdk/react/calendar';

const stepClassName = cn(
  buttonVariants({ variant: 'outline' }),
  'absolute size-7 bg-transparent p-0 opacity-50 hover:opacity-100 disabled:pointer-events-none disabled:opacity-25',
);

/** Day cell look; range ends stay primary while the days between take the accent. */
const calendarDayClassName = cn(
  'relative size-9 cursor-default rounded-md p-0 text-center text-sm outline-none transition-colors',
  'hover:bg-accent/20 focus-visible:ring-2 focus-visible:ring-ring',
  'data-[today]:font-semibold data-[today]:text-primary',
  'data-[outside]:text-muted-foreground data-[outside]:opacity-50',
  'data-[disabled]:pointer-events-none data-[disabled]:text-muted-foreground data-[disabled]:opacity-50',
  'data-[preview]:bg-accent/20 data-[range-middle]:rounded-none data-[range-middle]:bg-accent/20 data-[range-middle]:text-foreground',
  'data-[selected]:not-data-[range-middle]:bg-primary data-[selected]:not-data-[range-middle]:text-primary-foreground',
  'data-[range-start]:not-data-[range-end]:rounded-e-none data-[range-end]:not-data-[range-start]:rounded-s-none',
);

export interface CalendarMonthsProps {
  /** How many month grids to render; match the root's `months`. */
  months?: number;
  /** Extra classes per day, like a mark on days that hold events. */
  dayClassName?: (day: CalendarDayState) => string | undefined;
  /**
   * Replaces the visible heading between Previous and Next, e.g. month / year selects.
   * The month heading stays in the DOM (visually hidden) because it names the grid.
   */
  heading?: React.ReactNode;
  /** Hide the weekday header row. */
  hideWeekdays?: boolean;
}

/**
 * The styled heading, Previous / Next (named by `labels.previousMonth` /
 * `labels.nextMonth`) and a grid per month. Renders inside a Calendar or a
 * UI SDK Date Picker's content.
 */
function CalendarMonths({ months = 1, dayClassName, heading, hideWeekdays = false }: CalendarMonthsProps) {
  const labels = useUiLabels();
  return (
    <>
      <div className="relative flex h-7 items-center justify-center">
        <CalendarPrevious className={cn(stepClassName, 'start-1')} aria-label={labels.previousMonth}>
          <ChevronLeft className="size-4 rtl:rotate-180" aria-hidden />
        </CalendarPrevious>
        {heading ? (
          <>
            <CalendarHeading className="sr-only" />
            {heading}
          </>
        ) : (
          <CalendarHeading className="m-0 text-sm font-medium" />
        )}
        <CalendarNext className={cn(stepClassName, 'end-1')} aria-label={labels.nextMonth}>
          <ChevronRight className="size-4 rtl:rotate-180" aria-hidden />
        </CalendarNext>
      </div>
      <div className="mt-4 flex flex-col gap-4 sm:flex-row sm:items-start">
        {Array.from({ length: months }, (_, offset) => (
          <CalendarGrid key={offset} offset={offset} className="border-collapse">
            {hideWeekdays ? null : (
              <CalendarWeekdays>
                {(index) => (
                  <CalendarWeekday
                    index={index}
                    className="size-9 p-0 text-[0.8rem] font-normal text-muted-foreground"
                  />
                )}
              </CalendarWeekdays>
            )}
            <CalendarWeeks>
              {(cell) => (
                <CalendarDay
                  value={cell.date}
                  className={(day) => cn(calendarDayClassName, dayClassName?.(day))}
                />
              )}
            </CalendarWeeks>
          </CalendarGrid>
        ))}
      </div>
    </>
  );
}

export type CalendarProps = React.ComponentProps<typeof CalendarPrimitive> &
  Pick<CalendarMonthsProps, 'dayClassName'>;

/**
 * Months of days with one tab stop. Pass children to compose the UI SDK parts yourself.
 * Weekday headers default to `weekdayFormat="narrow"` so every locale fits a day column
 * (screen readers still hear full names).
 */
function Calendar({ className, dayClassName, months = 1, weekdayFormat = 'narrow', children, ...props }: CalendarProps) {
  return (
    <CalendarPrimitive
      months={months}
      weekdayFormat={weekdayFormat}
      className={cn('w-fit p-3', className)}
      {...props}
    >
      {children ?? <CalendarMonths months={months} dayClassName={dayClassName} />}
    </CalendarPrimitive>
  );
}

export { Calendar, CalendarMonths };
