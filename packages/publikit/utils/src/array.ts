/**
 * Add `value` to `array` when absent, remove it when present.
 *
 * Always returns a new array, so it is safe to pass straight to a state setter.
 */
export function toggleArrayValue<T>(array: readonly T[], value: T): T[] {
  return array.includes(value) ? array.filter((item) => item !== value) : [...array, value];
}
