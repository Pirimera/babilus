import { describe, expect, it } from 'vitest';
import { numberFormatter } from '../src/intl';

describe('numberFormatter', () => {
  it('reuses the formatter for the same locale and options', () => {
    expect(numberFormatter('tr', { maximumFractionDigits: 1 })).toBe(
      numberFormatter('tr', { maximumFractionDigits: 1 }),
    );
  });

  it('builds a separate formatter per locale and per options', () => {
    const base = numberFormatter('tr', { maximumFractionDigits: 1 });
    expect(numberFormatter('en', { maximumFractionDigits: 1 })).not.toBe(base);
    expect(numberFormatter('tr', { maximumFractionDigits: 2 })).not.toBe(base);
    expect(numberFormatter('tr')).not.toBe(numberFormatter());
  });
});
