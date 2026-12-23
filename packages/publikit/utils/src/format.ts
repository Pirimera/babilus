import { numberFormatter } from './intl';

/**
 * Format a byte count as a human-readable string. Pass `locale` to use its
 * decimal separator (1,18 MB in Turkish); without it the number is plain JS.
 */
export function formatBytes(bytes: number, locale?: string): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return '0 B';
  }

  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.min(
    Math.floor(Math.log(bytes) / Math.log(k)),
    sizes.length - 1
  );
  const value = parseFloat((bytes / Math.pow(k, i)).toFixed(2));
  const number = locale
    ? numberFormatter(locale, { maximumFractionDigits: 2 }).format(value)
    : String(value);
  return `${number} ${sizes[i]}`;
}

/**
 * Format a number in the given locale (1,234 · 1.234 · ١٬٢٣٤). Non-finite values
 * format as 0, like formatCompactNumber.
 */
export function formatNumber(
  value: number,
  locale?: string,
  options?: Intl.NumberFormatOptions,
): string {
  return numberFormatter(locale, options).format(Number.isFinite(value) ? value : 0);
}

/**
 * Format a count compactly in the given locale (1.2K, 1,2 B, 1.2 ألف).
 */
export function formatCompactNumber(value: number, locale?: string): string {
  return numberFormatter(locale, {
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(Number.isFinite(value) ? value : 0);
}

/**
 * Format elapsed seconds as `m:ss`, or `h:mm:ss` from one hour. Pass `locale`
 * to use its digits (e.g. Arabic-Indic numerals where the locale uses them).
 */
export function formatDuration(totalSeconds: number, locale?: string): string {
  const safe = Number.isFinite(totalSeconds) ? Math.max(0, Math.floor(totalSeconds)) : 0;
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const seconds = safe % 60;
  const plain = numberFormatter(locale, { useGrouping: false });
  const padded = numberFormatter(locale, { useGrouping: false, minimumIntegerDigits: 2 });
  if (hours > 0) return `${plain.format(hours)}:${padded.format(minutes)}:${padded.format(seconds)}`;
  return `${plain.format(minutes)}:${padded.format(seconds)}`;
}

/**
 * Calculate usage percentage capped at 100.
 */
export function calculateUsagePercentage(current: number, limit: number): number {
  if (!Number.isFinite(current) || !Number.isFinite(limit) || limit <= 0) {
    return 0;
  }

  if (current <= 0) {
    return 0;
  }

  return Math.min(100, Math.round((current / limit) * 100));
}
