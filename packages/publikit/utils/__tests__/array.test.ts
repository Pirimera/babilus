import { describe, expect, it } from 'vitest';
import { toggleArrayValue } from '../src/array';

describe('toggleArrayValue', () => {
  it('appends a value that is not present', () => {
    expect(toggleArrayValue(['a'], 'b')).toEqual(['a', 'b']);
  });

  it('removes a value that is present', () => {
    expect(toggleArrayValue(['a', 'b', 'c'], 'b')).toEqual(['a', 'c']);
  });

  it('removes every occurrence of a duplicated value', () => {
    expect(toggleArrayValue(['a', 'b', 'a'], 'a')).toEqual(['b']);
  });

  it('never mutates the input array', () => {
    const input = ['a'];

    expect(toggleArrayValue(input, 'b')).not.toBe(input);
    expect(input).toEqual(['a']);
  });
});
