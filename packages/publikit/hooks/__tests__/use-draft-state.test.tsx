import { describe, expect, it } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useDraftState } from '../src/use-draft-state';

describe('useDraftState', () => {
  it('shows the persisted value until an edit is made', () => {
    const { result } = renderHook(() => useDraftState('server', 'a'));
    expect(result.current.value).toBe('server');
    expect(result.current.isDirty).toBe(false);
    act(() => result.current.setValue('typed'));
    expect(result.current.value).toBe('typed');
    expect(result.current.isDirty).toBe(true);
  });

  it('drops the draft when the key changes', () => {
    const { result, rerender } = renderHook(
      ({ persisted, draftKey }: { persisted: string; draftKey: string }) =>
        useDraftState(persisted, draftKey),
      { initialProps: { persisted: 'one', draftKey: 'a' } },
    );
    act(() => result.current.setValue('edited'));
    expect(result.current.value).toBe('edited');
    rerender({ persisted: 'two', draftKey: 'b' });
    expect(result.current.value).toBe('two');
    expect(result.current.isDirty).toBe(false);
  });

  it('keeps the draft when only the persisted identity changes', () => {
    const { result, rerender } = renderHook(
      ({ persisted, draftKey }: { persisted: string; draftKey: string }) =>
        useDraftState(persisted, draftKey),
      { initialProps: { persisted: 'one', draftKey: 'a' } },
    );
    act(() => result.current.setValue('edited'));
    rerender({ persisted: 'one-again', draftKey: 'a' });
    expect(result.current.value).toBe('edited');
  });

  it('applies updater functions against the current value and resets', () => {
    const { result } = renderHook(() => useDraftState(1, 'a'));
    act(() => result.current.setValue((n) => n + 1));
    act(() => result.current.setValue((n) => n + 1));
    expect(result.current.value).toBe(3);
    act(() => result.current.reset());
    expect(result.current.value).toBe(1);
  });
});
