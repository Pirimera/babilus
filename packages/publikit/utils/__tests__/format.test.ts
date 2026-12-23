import { describe, it, expect } from 'vitest';
import { formatBytes, formatCompactNumber, formatDuration, formatNumber, calculateUsagePercentage } from '../src/format';

describe('formatDuration', () => {
  it('formats minutes and hours', () => {
    expect(formatDuration(0)).toBe('0:00');
    expect(formatDuration(65)).toBe('1:05');
    expect(formatDuration(3723)).toBe('1:02:03');
  });

  it('clamps negative and fractional input', () => {
    expect(formatDuration(-5)).toBe('0:00');
    expect(formatDuration(59.9)).toBe('0:59');
    expect(formatDuration(Number.NaN)).toBe('0:00');
    expect(formatDuration(3723, 'tr')).toBe('1:02:03');
    expect(formatDuration(65, 'ar-EG')).toBe('١:٠٥');
  });
});

describe('formatBytes', () => {
  it('returns 0 B for non-positive values', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(-10)).toBe('0 B');
    expect(formatBytes(Number.NaN)).toBe('0 B');
    expect(formatBytes(Number.POSITIVE_INFINITY)).toBe('0 B');
  });

  it('formats common units', () => {
    expect(formatBytes(500)).toBe('500 B');
    expect(formatBytes(1024)).toBe('1 KB');
    expect(formatBytes(1048576)).toBe('1 MB');
    expect(formatBytes(1234567)).toBe('1.18 MB');
    expect(formatBytes(1099511627776)).toBe('1 TB');
    expect(formatBytes(1234567, 'tr')).toBe('1,18 MB');
    expect(formatBytes(1099511627776 * 1024)).toBe('1024 TB');
  });
});

describe('calculateUsagePercentage', () => {
  it('returns 0 for invalid limits', () => {
    expect(calculateUsagePercentage(100, 0)).toBe(0);
    expect(calculateUsagePercentage(100, -1)).toBe(0);
    expect(calculateUsagePercentage(Number.NaN, 100)).toBe(0);
    expect(calculateUsagePercentage(100, Number.NaN)).toBe(0);
  });

  it('returns 0 for non-positive usage', () => {
    expect(calculateUsagePercentage(0, 100)).toBe(0);
    expect(calculateUsagePercentage(-10, 100)).toBe(0);
  });

  it('calculates and caps percentage', () => {
    expect(calculateUsagePercentage(50, 100)).toBe(50);
    expect(calculateUsagePercentage(150, 100)).toBe(100);
    expect(calculateUsagePercentage(1, 3)).toBe(33);
  });
});

describe('formatCompactNumber', () => {
  it('abbreviates in the given locale', () => {
    expect(formatCompactNumber(999, 'en')).toBe('999');
    expect(formatCompactNumber(1234, 'en')).toBe('1.2K');
    expect(formatCompactNumber(1_250_000, 'en')).toBe('1.3M');
    expect(formatCompactNumber(1234, 'tr')).toBe('1,2\u00a0B');
  });

  it('treats non-finite values as zero', () => {
    expect(formatCompactNumber(Number.NaN, 'en')).toBe('0');
  });
});

describe('formatNumber', () => {
  it('uses the given locale\'s separators', () => {
    expect(formatNumber(1234567, 'en')).toBe('1,234,567');
    expect(formatNumber(1234567, 'tr')).toBe('1.234.567');
    expect(formatNumber(0.5, 'en', { style: 'percent' })).toBe('50%');
  });

  it('formats non-finite values as 0', () => {
    expect(formatNumber(Number.NaN, 'en')).toBe('0');
    expect(formatNumber(Number.POSITIVE_INFINITY, 'en')).toBe('0');
  });
});
