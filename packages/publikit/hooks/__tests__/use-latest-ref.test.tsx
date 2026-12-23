import { useLayoutEffect } from 'react';
import { describe, expect, it } from 'vitest';
import { renderHook } from '@testing-library/react';
import { useLatestRef } from '../src/use-latest-ref';

describe('useLatestRef', () => {
  it('holds the committed value by the time layout effects run', () => {
    const seenInLayoutEffect: string[] = [];

    const { rerender, result } = renderHook(
      ({ value }: { value: string }) => {
        const ref = useLatestRef(value);
        useLayoutEffect(() => {
          seenInLayoutEffect.push(ref.current);
        });
        return ref;
      },
      { initialProps: { value: 'first' } },
    );
    rerender({ value: 'second' });

    expect(seenInLayoutEffect).toEqual(['first', 'second']);
    expect(result.current.current).toBe('second');
  });

  it('returns the same ref object across renders', () => {
    const { rerender, result } = renderHook(({ value }) => useLatestRef(value), {
      initialProps: { value: 1 },
    });
    const ref = result.current;
    rerender({ value: 2 });
    expect(result.current).toBe(ref);
  });
});
