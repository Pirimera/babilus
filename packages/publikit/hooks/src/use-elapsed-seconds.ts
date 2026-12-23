import { useNow } from './use-now';

/**
 * Seconds elapsed since `since` (ISO string or epoch ms), ticking once per second.
 * Without an origin (`null`, or a value that is not a date) it stays at 0 and does not tick.
 */
export function useElapsedSeconds(since: string | number | null): number {
  const parsed = since === null ? null : typeof since === 'number' ? since : Date.parse(since);
  const start = parsed !== null && Number.isFinite(parsed) ? parsed : null;
  const now = useNow(1000, { enabled: start !== null });

  return start === null ? 0 : Math.max(0, Math.floor((now - start) / 1000));
}
