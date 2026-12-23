/**
 * One look for the inputs typed a part at a time (`DateInput`, `TimeInput`): the box matches
 * `Input`, and each part is a small field inside it.
 */

/** The box around the segments. */
export const segmentedInputClassName =
  "flex h-10 w-full items-center rounded-md border border-input bg-background px-3 py-2 text-base tabular-nums ring-offset-background focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 md:text-sm data-[invalid]:border-destructive data-[invalid]:focus-within:ring-destructive/50 has-aria-invalid:border-destructive has-aria-invalid:focus-within:ring-destructive/50 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50";

/** One part: a unit the reader types in, or the text between two of them (`data-type="literal"`). */
export const segmentedInputSegmentClassName =
  "rounded-sm bg-transparent px-0.5 text-center outline-none focus:bg-accent focus:text-accent-foreground data-[empty]:text-muted-foreground data-[type=literal]:px-0 data-[type=literal]:text-muted-foreground data-[disabled]:cursor-not-allowed";
