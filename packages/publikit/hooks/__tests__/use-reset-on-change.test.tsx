import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useResetOnChange } from '../src/use-reset-on-change';

function useSeededValue(seed: string, open: boolean) {
  const [value, setValue] = useState('');
  useResetOnChange([open, seed], () => {
    if (open) setValue(seed);
  });
  return { value, setValue };
}

describe('useResetOnChange', () => {
  it('seeds state on the first render', () => {
    const { result } = renderHook(() => useSeededValue('server', true));
    expect(result.current.value).toBe('server');
  });

  it('keeps local edits while the dependencies are unchanged', () => {
    const { result, rerender } = renderHook(
      ({ seed, open }: { seed: string; open: boolean }) => useSeededValue(seed, open),
      { initialProps: { seed: 'server', open: true } },
    );
    act(() => result.current.setValue('typed'));
    rerender({ seed: 'server', open: true });
    expect(result.current.value).toBe('typed');
  });

  it('re-seeds when a dependency changes, including a reopen with the same seed', () => {
    const { result, rerender } = renderHook(
      ({ seed, open }: { seed: string; open: boolean }) => useSeededValue(seed, open),
      { initialProps: { seed: 'one', open: true } },
    );
    act(() => result.current.setValue('typed'));
    rerender({ seed: 'two', open: true });
    expect(result.current.value).toBe('two');

    act(() => result.current.setValue('typed again'));
    rerender({ seed: 'two', open: false });
    expect(result.current.value).toBe('typed again');
    rerender({ seed: 'two', open: true });
    expect(result.current.value).toBe('two');
  });

  it('runs once per change', () => {
    const reset = vi.fn();
    const { rerender } = renderHook(({ dep }: { dep: number }) => useResetOnChange([dep], reset), {
      initialProps: { dep: 1 },
    });
    rerender({ dep: 1 });
    rerender({ dep: 2 });
    rerender({ dep: 2 });
    expect(reset).toHaveBeenCalledTimes(2);
  });
});
