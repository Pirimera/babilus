/**
 * Deterministic 0–1 value for a seed.
 *
 * Decorative visuals (waveform bars, skeleton widths) need varied-looking sizes
 * without `Math.random()`, which would make renders impure and shift on every
 * paint.
 */
export function pseudoRandom(seed: number): number {
  const x = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
  return x - Math.floor(x);
}

/** Deterministic bar heights in `[min, min + range)`, one per bar. */
export function pseudoRandomBars(count: number, min: number, range: number, offset = 0): number[] {
  return Array.from({ length: count }, (_, index) => min + pseudoRandom(index + offset) * range);
}
