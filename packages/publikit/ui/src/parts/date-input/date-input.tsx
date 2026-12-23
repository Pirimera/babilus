import * as React from "react";
import { DateInput as DateInputPrimitive, DateInputSegment } from "@ui-sdk/react/date-input";

import { cn } from "@publikit/utils";
import { segmentedInputClassName, segmentedInputSegmentClassName } from "../../internal/segmented-input-class-names";

export type DateInputProps = Omit<React.ComponentProps<typeof DateInputPrimitive>, "children" | "className"> & {
  /** Classes for the field box. */
  className?: string;
  /** Classes for each part (day, month, year, …) and the text between them. */
  segmentClassName?: string;
};

/**
 * A date typed a part at a time, in the order the reader's language writes it. The value is
 * the ISO string a native date input gives: `"2026-11-02"`, or with a time `granularity`
 * (`hour`, `minute`, `second`) `"2026-11-02T14:30"`; `null` while empty or half typed.
 * For choosing from a calendar or a range, use `DatePicker`.
 */
function DateInput({ className, segmentClassName, ...props }: DateInputProps) {
  return (
    <DateInputPrimitive className={cn(segmentedInputClassName, className)} {...props}>
      {({ segments }) =>
        segments.map((segment) => (
          <DateInputSegment
            key={segment.key}
            segment={segment}
            className={cn(segmentedInputSegmentClassName, segmentClassName)}
          />
        ))
      }
    </DateInputPrimitive>
  );
}

export { DateInput };
