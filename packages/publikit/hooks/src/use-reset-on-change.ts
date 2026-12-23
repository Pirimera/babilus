import { useState } from 'react';

function sameDeps(previous: readonly unknown[], next: readonly unknown[]): boolean {
  return previous.length === next.length && previous.every((dep, index) => Object.is(dep, next[index]));
}

/**
 * Re-seeds local state whenever `deps` change, without a syncing effect.
 *
 * `reset` runs during render on the first render and whenever any dependency
 * differs (by `Object.is`, like effect dependencies) from the last run — React's
 * "adjusting state when a prop changes" pattern. React discards that render and
 * retries with the new state before painting, so a reopened form never shows
 * the previous session's values for a frame.
 *
 * `reset` may only set state owned by the calling component. Every dependency
 * must be stable across that component's own re-renders (props, query data,
 * memoized values, primitives) — a value rebuilt on every render would reset
 * forever.
 */
export function useResetOnChange(deps: readonly unknown[], reset: () => void): void {
  const [synced, setSynced] = useState<readonly unknown[] | null>(null);
  if (synced === null || !sameDeps(synced, deps)) {
    setSynced(deps);
    reset();
  }
}
