import { useEffect, useMemo, useState } from 'react';

import { useNow } from './use-now';

const MINUTE_MS = 60_000;
const HOUR_MS = 60 * MINUTE_MS;
const DAY_MS = 24 * HOUR_MS;

/** How often a relative label for a date of this age can change. */
function getUpdateInterval(ageMs: number): number {
  if (ageMs < MINUTE_MS) return 10_000;
  if (ageMs < HOUR_MS) return 30_000;
  if (ageMs < DAY_MS) return 5 * MINUTE_MS;
  return HOUR_MS;
}

/** True while `element` is on screen (or close to it); always true without one. */
function useIsOnScreen(element: Element | null | undefined): boolean {
  const [offScreenElement, setOffScreenElement] = useState<Element | null>(null);

  useEffect(() => {
    if (!element) return;
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[entries.length - 1];
        if (entry) setOffScreenElement(entry.isIntersecting ? null : element);
      },
      { rootMargin: '50px', threshold: 0.01 },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [element]);

  return !element || offScreenElement !== element;
}

/**
 * The current time for rendering a relative timestamp of `date`.
 *
 * Re-renders as often as the label can change: every 10 seconds for a date
 * under a minute old, down to hourly for one older than a day. Timestamps of
 * the same age share one timer, and nothing ticks while the tab is hidden.
 * Pass `element` to also pause while it is off screen.
 */
export function useLiveTimestamp(date: Date, element?: Element | null): Date {
  const isOnScreen = useIsOnScreen(element);
  const timeMs = date.getTime();
  const [cadence, setCadence] = useState(() => ({
    timeMs,
    interval: getUpdateInterval(Date.now() - timeMs),
  }));
  // An invalid date has no age to follow.
  const now = useNow(cadence.interval, { enabled: isOnScreen && !Number.isNaN(timeMs) });

  // Each tick re-renders, so an ageing date moves to the slower clocks by
  // itself. Only ever to a slower one: the first read of the clock it moves to
  // can be older than the tick that moved it, and must not move it back.
  const interval = getUpdateInterval(now - timeMs);
  if (!Object.is(cadence.timeMs, timeMs) || interval > cadence.interval) {
    setCadence({ timeMs, interval });
  }

  return useMemo(() => new Date(now), [now]);
}
