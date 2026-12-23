import { describe, expect, it } from 'vitest';
import { getLocalizedText, localeCode } from '../src/localized';

describe('getLocalizedText', () => {
  it('returns the requested language, then en, then the first value', () => {
    expect(getLocalizedText({ en: 'Hello', tr: 'Merhaba' }, 'tr')).toBe('Merhaba');
    expect(getLocalizedText({ ar: 'مرحبا', en: 'Hello' }, 'tr')).toBe('Hello');
    expect(getLocalizedText({ tr: 'Merhaba' }, 'en')).toBe('Merhaba');
  });

  it('drops the region from the language', () => {
    expect(getLocalizedText({ en: 'Hello', tr: 'Merhaba' }, 'tr-TR')).toBe('Merhaba');
  });

  it('skips blank and non-string values', () => {
    expect(getLocalizedText({ tr: '  ', en: 'Hello' }, 'tr')).toBe('Hello');
    expect(getLocalizedText({ tr: 3, ar: 'مرحبا' }, 'tr')).toBe('مرحبا');
  });

  it('passes strings through and falls back for empty or non-map input', () => {
    expect(getLocalizedText('Plain')).toBe('Plain');
    expect(getLocalizedText('', 'en', 'Untitled')).toBe('Untitled');
    expect(getLocalizedText('  ', 'en', 'Untitled')).toBe('Untitled');
    expect(getLocalizedText(null, 'en', 'Untitled')).toBe('Untitled');
    expect(getLocalizedText({}, 'en', 'Untitled')).toBe('Untitled');
    expect(getLocalizedText(['a'], 'en', 'Untitled')).toBe('Untitled');
    expect(getLocalizedText(42)).toBe('');
  });
});

describe('localeCode', () => {
  it('drops the region and lowercases', () => {
    expect(localeCode('tr-TR')).toBe('tr');
    expect(localeCode('AR')).toBe('ar');
    expect(localeCode('')).toBe('en');
  });
});
