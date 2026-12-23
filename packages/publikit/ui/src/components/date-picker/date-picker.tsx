import { isValidElement, useState, type ComponentType, type MouseEvent, type ReactNode } from 'react';
import {
  addDays,
  differenceInCalendarDays,
  format,
  getMonth,
  getYear,
  isSameDay,
  setMonth,
  setYear,
  startOfDay,
  startOfWeek,
  endOfWeek,
  type Locale,
} from 'date-fns';
import {
  CalendarMonthSelect,
  CalendarYearSelect,
  DatePicker as DatePickerPrimitive,
  DatePickerContent,
  DatePickerTrigger,
  type DatePickerValue,
} from '@ui-sdk/react/date-picker';
import { Calendar as CalendarIcon, ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from '@publikit/utils';
import {
  formatDateByGranularity,
  formatRangeByGranularity,
  shiftDateByGranularity,
  shiftRangeByGranularity,
  snapRangeToGranularity,
  type DateRange,
  type DatePickerGranularity,
  type GranularityOptions,
  type WeekStartsOn,
} from './date-granularity';
import { fromISODate, toISODate } from './iso-date';
import { useUiLabels, useComponentLabels } from '../../labels/ui-labels-context';
import { CalendarMonths } from '../../parts/calendar';
import { Button } from '../../parts/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../parts/select';

export type { DateRange, DatePickerGranularity, WeekStartsOn };

export type DatePickerMode = 'single' | 'range';

export type DatePickerAlign = 'start' | 'center' | 'end';

/** Trigger shape. `pill` is a compact rounded-full trigger for filter bars. */
export type DatePickerVariant = 'default' | 'pill';

export interface DatePickerClassNames {
  root?: string;
  trigger?: string;
  triggerEmpty?: string;
  triggerSelected?: string;
  icon?: string;
  placeholder?: string;
  value?: string;
  content?: string;
  calendar?: string;
  navButton?: string;
  todayButton?: string;
}

export interface DatePickerLabels {
  /** Text shown when no date is selected. */
  placeholder?: string;
  /** Accessible label for the previous-period button. Default: `Previous`. */
  previous?: string;
  /** Accessible label for the next-period button. Default: `Next`. */
  next?: string;
  /** Label of the Today button when `showToday` is on. Default: `Today`. */
  today?: string;
}

export interface DatePickerSlots {
  /** Replace the default leading icon. Set `showIcon={false}` to remove it entirely. */
  icon?: ComponentType<{ className?: string }>;
}

export interface DatePickerYearRange {
  from: number;
  to: number;
}

interface DatePickerBaseProps {
  /** Hide the popover trigger icon. Default: `true`. */
  showIcon?: boolean;
  /** Disable the trigger. */
  disabled?: boolean;
  /** Earliest selectable day. */
  min?: Date;
  /** Latest selectable day. */
  max?: Date;
  /** Controlled open state. */
  open?: boolean;
  /** Open state change handler (use with `open` for controlled usage). */
  onOpenChange?: (open: boolean) => void;
  /** date-fns locale forwarded to the calendar and default formatters. */
  locale?: Locale;
  /** First day of the week. Defaults to the locale's week start. */
  weekStartsOn?: WeekStartsOn;
  /**
   * Selection unit. When set, picks snap to whole periods, the trigger label is
   * formatted per period, and month/year use dedicated pickers. Unset keeps the
   * plain day calendar.
   */
  granularity?: DatePickerGranularity;
  /**
   * Period used by previous/next when `showNavigation` is on.
   * Defaults to `granularity`, then `day`.
   */
  navigationUnit?: DatePickerGranularity;
  /** Render previous/next buttons that shift the value by one navigation unit. */
  showNavigation?: boolean;
  /**
   * Render a Today button. Single mode jumps to today; range keeps the day
   * count and starts at today unless `getTodayValue` overrides.
   */
  showToday?: boolean;
  /** Years offered by month/year pickers. Default: current year ± 10. */
  yearRange?: DatePickerYearRange;
  /** Number of months to render. Defaults to 1 (single) / 2 (range). */
  numberOfMonths?: number;
  /** Popover alignment relative to the trigger. Default: `start`. */
  align?: DatePickerAlign;
  variant?: DatePickerVariant;
  /** Custom trigger content. Overrides the default formatted label. */
  children?: ReactNode;
  className?: string;
  classNames?: DatePickerClassNames;
  labels?: DatePickerLabels;
  slots?: DatePickerSlots;
}

export interface DatePickerSingleProps extends DatePickerBaseProps {
  mode?: 'single';
  value?: Date;
  onChange: (value: Date | undefined) => void;
  /** Format the selected date. Defaults to `MMM d, yyyy` (or the granularity format). */
  formatValue?: (date: Date, locale?: Locale) => string;
  /** Close the popover after a date is picked. Default: `true`. */
  closeOnSelect?: boolean;
  /** Override how Today computes the next single value. */
  getTodayValue?: (current: Date | undefined) => Date;
}

export interface DatePickerRangeProps extends DatePickerBaseProps {
  mode: 'range';
  value?: DateRange;
  onChange: (value: DateRange | undefined) => void;
  /** Format the selected range. Defaults to `MMM d, yyyy - MMM d, yyyy` (or the granularity format). */
  formatValue?: (range: DateRange, locale?: Locale) => string;
  /** Close the popover once both ends of the range are selected. Default: `true`. */
  closeOnSelect?: boolean;
  /** Override how Today computes the next range. */
  getTodayValue?: (current: DateRange | undefined) => DateRange;
}

export type DatePickerProps = DatePickerSingleProps | DatePickerRangeProps;

const DEFAULT_YEAR_SPAN = 10;

const VARIANT_TRIGGER_CLASS_NAMES: Record<DatePickerVariant, string> = {
  default: 'justify-start gap-2 text-start font-normal',
  pill:
    'h-8 min-w-[140px] gap-2 rounded-full text-sm font-normal focus-visible:ring-0 focus-visible:ring-offset-0 focus-visible:border-primary',
};

const VARIANT_SELECTED_CLASS_NAMES: Record<DatePickerVariant, string> = {
  default: '',
  pill: 'border-primary text-primary',
};

const PERIOD_SELECT_CLASS_NAME =
  'h-7 rounded-md border border-input bg-transparent px-1.5 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring';

function toPickerValue(props: DatePickerProps): DatePickerValue {
  if (props.mode === 'range') {
    const from = props.value?.from;
    if (!from) return null;
    return [toISODate(from), toISODate(props.value?.to ?? from)];
  }
  return props.value ? toISODate(props.value) : null;
}

function formatSingle(date: Date, locale?: Locale): string {
  return format(date, 'MMM d, yyyy', { locale });
}

function formatRangeValue(range: DateRange, locale?: Locale): string {
  if (!range.from) return '';
  if (!range.to || isSameDay(range.from, range.to)) return format(range.from, 'MMM d, yyyy', { locale });
  return `${format(range.from, 'MMM d, yyyy', { locale })} - ${format(range.to, 'MMM d, yyyy', { locale })}`;
}

function hasValue(props: DatePickerProps): boolean {
  if (props.mode === 'range') return Boolean(props.value?.from);
  return Boolean(props.value);
}

function getTriggerLabel(
  props: DatePickerProps,
  periodOptions: GranularityOptions,
  placeholder: string,
): string {
  const { granularity, locale } = props;

  if (props.mode === 'range') {
    if (!props.value?.from) return placeholder;
    if (props.formatValue) return props.formatValue(props.value, locale);
    return granularity
      ? formatRangeByGranularity(props.value, granularity, periodOptions)
      : formatRangeValue(props.value, locale);
  }

  if (!props.value) return placeholder;
  if (props.formatValue) return props.formatValue(props.value, locale);
  return granularity
    ? formatDateByGranularity(props.value, granularity, periodOptions)
    : formatSingle(props.value, locale);
}

function getYears(range: DatePickerYearRange | undefined): number[] {
  const current = new Date().getFullYear();
  const from = range?.from ?? current - DEFAULT_YEAR_SPAN;
  const to = range?.to ?? current + DEFAULT_YEAR_SPAN;
  return Array.from({ length: Math.max(0, to - from + 1) }, (_, i) => from + i);
}

interface PeriodGridProps {
  value: Date | undefined;
  years: number[];
  locale?: Locale;
  onPick: (date: Date) => void;
}

function MonthGrid({ value, years, locale, onPick }: PeriodGridProps) {
  const base = value ?? new Date();
  const selectedYear = getYear(base);

  return (
    <div className="w-[280px] space-y-3 p-3" data-slot="date-picker-month-grid">
      <Select
        value={selectedYear.toString()}
        onValueChange={(year) => {
          if (year) onPick(setYear(base, Number(year)));
        }}
      >
        <SelectTrigger className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {years.map((year) => (
            <SelectItem key={year} value={year.toString()}>
              {year}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <div className="grid grid-cols-3 gap-2">
        {Array.from({ length: 12 }, (_, month) => (
          <Button
            key={month}
            type="button"
            variant={value && getMonth(value) === month ? 'default' : 'outline'}
            size="sm"
            className="h-9 text-xs"
            onClick={() => onPick(setMonth(base, month))}
          >
            {format(new Date(selectedYear, month, 1), 'MMM', { locale })}
          </Button>
        ))}
      </div>
    </div>
  );
}

function YearGrid({ value, years, onPick }: PeriodGridProps) {
  const base = value ?? new Date();

  return (
    <div className="w-[280px] p-3" data-slot="date-picker-year-grid">
      <div className="grid grid-cols-4 gap-2">
        {years.map((year) => (
          <Button
            key={year}
            type="button"
            variant={value && getYear(value) === year ? 'default' : 'outline'}
            size="sm"
            className="h-9 text-xs"
            onClick={() => onPick(setYear(base, year))}
          >
            {year}
          </Button>
        ))}
      </div>
    </div>
  );
}

function defaultTodaySingle(): Date {
  return startOfDay(new Date());
}

/** Same day count as `current`, starting at today. Empty → today alone. */
function defaultTodayRange(current: DateRange | undefined): DateRange {
  const today = startOfDay(new Date());
  if (!current?.from) return { from: today, to: today };
  const end = current.to ?? current.from;
  const spanDays = Math.max(0, differenceInCalendarDays(end, current.from));
  return { from: today, to: addDays(today, spanDays) };
}

/**
 * Popover-triggered date picker built on the UI SDK Date Picker.
 *
 * Supports single-date and range selection via `mode`, optional period
 * `granularity` (day / week / month / year) with previous/next navigation,
 * a Today control, slot-aware styling, custom triggers, and pluggable
 * formatters. Domain-agnostic and package-ready: pass a `locale` for localized
 * formatting.
 */
export function DatePicker(props: DatePickerProps) {
  const {
    showIcon = true,
    disabled,
    open,
    onOpenChange,
    locale,
    weekStartsOn,
    granularity,
    navigationUnit,
    showNavigation = false,
    showToday = false,
    yearRange,
    numberOfMonths,
    align = 'start',
    variant = 'default',
    children,
    className,
    classNames,
    labels: labelsProp,
    slots,
  } = props;
  const labels = useComponentLabels('datePicker', labelsProp);

  const isControlled = open !== undefined;
  const [internalOpen, setInternalOpen] = useState(false);
  const isOpen = isControlled ? open : internalOpen;

  const setOpen = (next: boolean) => {
    if (!isControlled) setInternalOpen(next);
    onOpenChange?.(next);
  };

  const baseLabels = useUiLabels();
  const periodOptions: GranularityOptions = { locale, weekStartsOn };
  const selected = hasValue(props);
  const Icon = slots?.icon ?? CalendarIcon;
  const usesPeriodDropdown = granularity === 'month' || granularity === 'year';
  const defaultMonths =
    props.mode === 'range' && !usesPeriodDropdown ? 2 : 1;
  const months = numberOfMonths ?? defaultMonths;
  const years = getYears(yearRange);
  const navUnit = navigationUnit ?? granularity ?? 'day';

  const handleValueChange = (next: DatePickerValue) => {
    if (props.mode === 'range') {
      const range: DateRange | undefined = Array.isArray(next)
        ? { from: fromISODate(next[0]), to: fromISODate(next[1]) }
        : undefined;
      props.onChange(granularity ? snapRangeToGranularity(range, granularity, periodOptions) : range);
      return;
    }
    const date = typeof next === 'string' ? fromISODate(next) : undefined;
    props.onChange(date && granularity === 'week' ? startOfWeek(date, periodOptions) : date);
  };

  const navigate = (step: number) => (event: MouseEvent) => {
    event.stopPropagation();
    if (props.mode === 'range') {
      if (!props.value?.from) {
        const now = new Date();
        props.onChange({ from: now, to: now });
        return;
      }
      props.onChange(shiftRangeByGranularity(props.value, navUnit, step, periodOptions));
      return;
    }
    props.onChange(props.value ? shiftDateByGranularity(props.value, navUnit, step) : new Date());
  };

  const jumpToday = (event: MouseEvent) => {
    event.stopPropagation();
    if (props.mode === 'range') {
      props.onChange(props.getTodayValue?.(props.value) ?? defaultTodayRange(props.value));
      return;
    }
    props.onChange(props.getTodayValue?.(props.value) ?? defaultTodaySingle());
  };

  const min = props.min
    ? toISODate(props.min)
    : usesPeriodDropdown
      ? `${years[0] ?? getYear(new Date())}-01-01`
      : undefined;
  const max = props.max
    ? toISODate(props.max)
    : usesPeriodDropdown
      ? `${years[years.length - 1] ?? getYear(new Date())}-12-31`
      : undefined;

  const periodHeading =
    granularity === 'month' ? (
      <div className="flex items-center gap-1">
        <CalendarMonthSelect className={PERIOD_SELECT_CLASS_NAME} />
        <CalendarYearSelect className={PERIOD_SELECT_CLASS_NAME} />
      </div>
    ) : granularity === 'year' ? (
      <CalendarYearSelect className={PERIOD_SELECT_CLASS_NAME} />
    ) : undefined;

  const selectedWeek =
    props.mode !== 'range' && granularity === 'week' && props.value
      ? {
          from: toISODate(startOfWeek(props.value, periodOptions)),
          to: toISODate(endOfWeek(props.value, periodOptions)),
        }
      : null;

  const renderContent = () => {
    if (props.mode !== 'range' && (granularity === 'month' || granularity === 'year')) {
      const Grid = granularity === 'month' ? MonthGrid : YearGrid;
      return (
        <Grid
          value={props.value}
          years={years}
          locale={locale}
          onPick={(date) => {
            props.onChange(date);
            setOpen(false);
          }}
        />
      );
    }

    return (
      <div className={cn('p-3', classNames?.calendar)}>
        <CalendarMonths
          months={months}
          heading={props.mode === 'range' ? periodHeading : undefined}
          hideWeekdays={props.mode === 'range' && granularity === 'year'}
          dayClassName={
            selectedWeek
              ? (day) => (day.date >= selectedWeek.from && day.date <= selectedWeek.to ? 'bg-primary/10' : undefined)
              : undefined
          }
        />
      </div>
    );
  };

  const triggerLabel = getTriggerLabel(props, periodOptions, labels.placeholder);
  const chooseLabel = props.mode === 'range' ? baseLabels.chooseDates : baseLabels.chooseDate;
  const triggerAriaLabel = selected ? `${chooseLabel}, ${triggerLabel}` : chooseLabel;

  const navButtonClassName = cn(
    'h-8 w-8 rounded-full p-0 hover:bg-muted',
    classNames?.navButton,
  );

  const trigger = isValidElement(children) ? (
    <DatePickerTrigger render={children} aria-label={triggerAriaLabel} />
  ) : (
    <DatePickerTrigger
      render={
        <Button
          type="button"
          variant="outline"
          size={variant === 'pill' ? 'sm' : undefined}
          className={cn(
            VARIANT_TRIGGER_CLASS_NAMES[variant],
            !selected && variant === 'default' && 'text-muted-foreground',
            selected && VARIANT_SELECTED_CLASS_NAMES[variant],
            classNames?.trigger,
            selected ? classNames?.triggerSelected : classNames?.triggerEmpty,
            !showNavigation && !showToday && className,
          )}
          data-selected={selected}
        />
      }
      aria-label={triggerAriaLabel}
    >
      {children ?? (
        <>
          {showIcon && (
            <Icon className={cn('h-4 w-4 shrink-0 opacity-70', classNames?.icon)} data-slot="date-picker-icon" />
          )}
          <span
            className={cn('truncate', selected ? classNames?.value : classNames?.placeholder)}
            data-slot="date-picker-label"
          >
            {triggerLabel}
          </span>
        </>
      )}
    </DatePickerTrigger>
  );

  const picker = (
    <DatePickerPrimitive
      mode={props.mode === 'range' ? 'range' : 'single'}
      value={toPickerValue(props)}
      onValueChange={handleValueChange}
      open={isOpen}
      onOpenChange={setOpen}
      closeOnSelect={props.closeOnSelect ?? true}
      disabled={disabled}
      locale={locale?.code}
      weekStartsOn={weekStartsOn}
      months={months}
      min={min}
      max={max}
      className="contents"
    >
      {trigger}
      <DatePickerContent
        align={align}
        sideOffset={4}
        aria-label={chooseLabel}
        className={cn(
          'm-0 rounded-md border bg-popover p-0 text-popover-foreground shadow-md outline-none transition-[opacity,scale] duration-150 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 data-[ending-style]:scale-95 data-[ending-style]:opacity-0 motion-reduce:transition-none',
          classNames?.content,
        )}
      >
        {renderContent()}
      </DatePickerContent>
    </DatePickerPrimitive>
  );

  if (!showNavigation && !showToday) return picker;

  return (
    <div
      className={cn('flex items-center gap-0.5', classNames?.root, className)}
      data-slot="date-picker"
    >
      {showNavigation ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className={navButtonClassName}
          disabled={disabled}
          onClick={navigate(-1)}
          aria-label={labels.previous}
        >
          <ChevronLeft className="h-4 w-4 rtl:rotate-180" />
        </Button>
      ) : null}
      {picker}
      {showNavigation ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className={navButtonClassName}
          disabled={disabled}
          onClick={navigate(1)}
          aria-label={labels.next}
        >
          <ChevronRight className="h-4 w-4 rtl:rotate-180" />
        </Button>
      ) : null}
      {showToday ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className={cn(classNames?.todayButton)}
          disabled={disabled}
          onClick={jumpToday}
        >
          {labels.today}
        </Button>
      ) : null}
    </div>
  );
}

DatePicker.displayName = 'DatePicker';
