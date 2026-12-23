import { useInsertionEffect, useRef, type MutableRefObject } from 'react';

/**
 * Keeps the latest value in a ref so long-lived listeners (pointer handlers,
 * canvas sessions, subscriptions) can read it without being re-created.
 *
 * The ref is written at commit, before any layout or passive effect runs, so
 * effects and event handlers always read the committed value. It must never
 * be read during render — derive from the prop or state instead.
 *
 * For a callback that is only called from effects, prefer React's
 * `useEffectEvent`.
 */
export function useLatestRef<T>(value: T): MutableRefObject<T> {
  const ref = useRef(value);

  useInsertionEffect(() => {
    ref.current = value;
  }, [value]);

  return ref;
}
