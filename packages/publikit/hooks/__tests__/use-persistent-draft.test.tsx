import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { usePersistentDraft, type DraftStorageAdapter } from '../src/use-persistent-draft';

function memoryStorage(seed: Record<string, string> = {}): DraftStorageAdapter & { data: Map<string, string> } {
  const data = new Map(Object.entries(seed));
  return {
    data,
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => void data.set(key, value),
    removeItem: (key) => void data.delete(key),
  };
}

const isEmpty = (value: string) => value === '';

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe('usePersistentDraft', () => {
  it('restores the stored draft for its key', () => {
    const storage = memoryStorage({ a: JSON.stringify('hello') });
    const { result } = renderHook(() => usePersistentDraft('a', { initial: '', storage }));
    expect(result.current.value).toBe('hello');
  });

  it('writes once typing pauses, not on every edit', () => {
    const storage = memoryStorage();
    const setItem = vi.spyOn(storage, 'setItem');
    const { result } = renderHook(() => usePersistentDraft('a', { initial: '', storage, debounceMs: 300 }));

    act(() => result.current.setValue('h'));
    act(() => result.current.setValue((text) => `${text}i`));
    expect(result.current.value).toBe('hi');
    expect(setItem).not.toHaveBeenCalled();

    act(() => vi.advanceTimersByTime(300));
    expect(setItem).toHaveBeenCalledTimes(1);
    expect(storage.data.get('a')).toBe(JSON.stringify('hi'));
  });

  it('writes a pending edit at once on unmount and when the key changes', () => {
    const storage = memoryStorage({ b: JSON.stringify('other') });
    const { result, rerender, unmount } = renderHook(
      ({ draftKey }: { draftKey: string }) => usePersistentDraft(draftKey, { initial: '', storage }),
      { initialProps: { draftKey: 'a' } },
    );

    act(() => result.current.setValue('for a'));
    rerender({ draftKey: 'b' });
    expect(storage.data.get('a')).toBe(JSON.stringify('for a'));
    expect(result.current.value).toBe('other');

    act(() => result.current.setValue('for b'));
    unmount();
    expect(storage.data.get('b')).toBe(JSON.stringify('for b'));
  });

  it('removes empty drafts and clears at once', () => {
    const storage = memoryStorage({ a: JSON.stringify('old') });
    const { result } = renderHook(() => usePersistentDraft('a', { initial: '', storage, isEmpty }));

    act(() => result.current.setValue(''));
    act(() => vi.advanceTimersByTime(300));
    expect(storage.data.has('a')).toBe(false);

    act(() => result.current.setValue('typed'));
    act(() => result.current.clear());
    expect(result.current.value).toBe('');
    act(() => vi.advanceTimersByTime(300));
    expect(storage.data.has('a')).toBe(false);
  });

  it('ignores stored values that fail parse or are not JSON', () => {
    const storage = memoryStorage({ a: '{broken', b: JSON.stringify(42) });
    const parse = (stored: unknown) => (typeof stored === 'string' ? stored : null);
    const first = renderHook(() => usePersistentDraft('a', { initial: 'none', storage, parse }));
    const second = renderHook(() => usePersistentDraft('b', { initial: 'none', storage, parse }));
    expect(first.result.current.value).toBe('none');
    expect(second.result.current.value).toBe('none');
  });

  it('keeps working in memory when storage throws', () => {
    const storage: DraftStorageAdapter = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('full');
      },
      removeItem: () => {
        throw new Error('blocked');
      },
    };
    const { result } = renderHook(() => usePersistentDraft('a', { initial: '', storage }));
    act(() => result.current.setValue('still here'));
    act(() => vi.advanceTimersByTime(300));
    expect(result.current.value).toBe('still here');
    act(() => result.current.clear());
    expect(result.current.value).toBe('');
  });

  it('keeps a null-key draft in memory only', () => {
    const storage = memoryStorage();
    const { result } = renderHook(() => usePersistentDraft(null, { initial: '', storage }));
    act(() => result.current.setValue('typed'));
    act(() => vi.advanceTimersByTime(300));
    expect(result.current.value).toBe('typed');
    expect(storage.data.size).toBe(0);
  });
});
