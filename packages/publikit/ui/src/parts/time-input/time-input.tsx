import * as React from "react";
import { TimeInput as TimeInputPrimitive, TimeInputSegment } from "@ui-sdk/react/time-input";

import { cn } from "@publikit/utils";
import { segmentedInputClassName, segmentedInputSegmentClassName } from "../../internal/segmented-input-class-names";

export type TimeInputProps = Omit<React.ComponentProps<typeof TimeInputPrimitive>, "children" | "className"> & {
  /** Classes for the field box. */
  className?: string;
  /** Classes for each part (hour, minute, …) and the text between them. */
  segmentClassName?: string;
};

/**
 * A time of day typed a part at a time, on the clock the reader's language uses. The value is
 * the string a native time input gives: `"14:30"`, or `"14:30:15"` with
 * `granularity="second"`; `null` while empty or half typed.
 */
function TimeInput({ className, segmentClassName, ...props }: TimeInputProps) {
  return (
    <TimeInputPrimitive className={cn(segmentedInputClassName, className)} {...props}>
      {({ segments }) =>
        segments.map((segment) => (
          <TimeInputSegment
            key={segment.key}
            segment={segment}
            className={cn(segmentedInputSegmentClassName, segmentClassName)}
          />
        ))
      }
    </TimeInputPrimitive>
  );
}

export { TimeInput };
