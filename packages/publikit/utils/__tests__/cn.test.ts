import { describe, it, expect } from 'vitest';
import { cn } from '../src/cn';

describe('cn', () => {
  it('merges class names', () => {
    expect(cn('foo', 'bar')).toBe('foo bar');
  });

  it('handles conditional classes', () => {
    const isOn: boolean = true;
    const isOff: boolean = false;
    expect(cn('foo', isOn && 'bar', isOff && 'baz')).toBe('foo bar');
  });

  it('handles arrays and objects', () => {
    expect(cn('foo', ['bar'], { baz: true, qux: false })).toBe('foo bar baz');
  });

  it('handles undefined and null', () => {
    expect(cn('foo', undefined, null, 'bar')).toBe('foo bar');
  });

  it('resolves conflicting Tailwind classes with the last class winning', () => {
    expect(cn('px-4 py-2', 'px-2')).toBe('py-2 px-2');
  });
});
