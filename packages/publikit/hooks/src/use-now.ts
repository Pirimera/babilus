import { useCallback, useSyncExternalStore } from 'react';

interface Clock {
  subscribe: (listener: () => void) => () => void;
  getSnapshot: () => number;
}

/** A clock nobody listens to counts as current while it is younger than this. */
const IDLE_FRESH_MS = 1000;

/**
 * One timer per interval, shared by every component that asked for it.
 *
 * Ticks land on wall-clock multiples of the interval, so all consumers of a
 * clock turn over together and a minute clock turns over on the minute. The
 * timer runs only while someone listens and the tab is visible; coming back
 * to the tab ticks at once.
 */
function createClock(intervalMs: number): Clock {
  const listeners = new Set<() => void>();
  let now = Date.now();
  let timer: ReturnType<typeof setTimeout> | null = null;

  const stop = () => {
    if (timer !== null) clearTimeout(timer);
    timer = null;
  };

  const schedule = () => {
    timer = setTimeout(tick, intervalMs - (Date.now() % intervalMs));
  };

  const tick = () => {
    now = Date.now();
    schedule();
    notify();
  };

  const handleVisibilityChange = () => {
    stop();
    if (!document.hidden) tick();
  };

  const notify = () => listeners.forEach((listener) => listener());

  /** Either direction: the system clock can also be set back. */
  const refreshIfStale = (): boolean => {
    if (Math.abs(Date.now() - now) < Math.min(intervalMs, IDLE_FRESH_MS)) return false;
    now = Date.now();
    return true;
  };

  return {
    subscribe(listener) {
      // A component that joins between two ticks rendered the last tick's time,
      // which on a slow clock can be long ago. Bring the clock up to date for
      // it; the components already listening follow so they all agree.
      if (refreshIfStale()) notify();
      listeners.add(listener);
      if (listeners.size === 1) {
        document.addEventListener('visibilitychange', handleVisibilityChange);
        if (!document.hidden) schedule();
      }
      return () => {
        listeners.delete(listener);
        if (listeners.size > 0) return;
        stop();
        document.removeEventListener('visibilitychange', handleVisibilityChange);
      };
    },
    getSnapshot() {
      if (listeners.size === 0) refreshIfStale();
      return now;
    },
  };
}

const clocks = new Map<number, Clock>();

function getClock(intervalMs: number): Clock {
  let clock = clocks.get(intervalMs);
  if (!clock) {
    clock = createClock(intervalMs);
    clocks.set(intervalMs, clock);
  }
  return clock;
}

const unsubscribeFromNothing = () => undefined;
const subscribeToNothing = () => unsubscribeFromNothing;

export interface UseNowOptions {
  /** `false` stops the re-renders; the hook then returns the time of its last render. */
  enabled?: boolean;
}

/**
 * The current time in epoch milliseconds, re-rendering every `intervalMs`.
 *
 * Components using the same interval share one timer and update together, on
 * wall-clock multiples of the interval (`60_000` turns over on the minute).
 * Nothing ticks while the tab is hidden.
 */
export function useNow(intervalMs: number, { enabled = true }: UseNowOptions = {}): number {
  const clock = getClock(intervalMs);
  const subscribe = useCallback(
    (listener: () => void) => (enabled ? clock.subscribe(listener) : subscribeToNothing()),
    [clock, enabled],
  );
  return useSyncExternalStore(subscribe, clock.getSnapshot, clock.getSnapshot);
}
