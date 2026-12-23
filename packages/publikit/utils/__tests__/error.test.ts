import { describe, it, expect } from 'vitest';
import { getErrorMessage } from '../src/error';

describe('getErrorMessage', () => {
  it('returns Error message', () => {
    expect(getErrorMessage(new Error('Boom'), 'Default')).toBe('Boom');
  });

  it('returns string errors directly', () => {
    expect(getErrorMessage('Network failed', 'Default')).toBe('Network failed');
  });

  it('returns object message when present', () => {
    expect(getErrorMessage({ message: 'API error' }, 'Default')).toBe('API error');
  });

  it('falls back for empty values', () => {
    expect(getErrorMessage('', 'Default')).toBe('Default');
    expect(getErrorMessage('   ', 'Default')).toBe('Default');
    expect(getErrorMessage(null, 'Default')).toBe('Default');
    expect(getErrorMessage(new Error(''), 'Default')).toBe('Default');
    expect(getErrorMessage({ message: 123 }, 'Default')).toBe('Default');
  });
});
