import { useCallback, useEffect, useMemo, useState } from 'react';
import { debounce } from '@publikit/utils';

const SAVE_DEBOUNCE_MS = 300;

export interface DraftStorageAdapter {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface UsePersistentDraftOptions<T> {
  /** Value when nothing is stored (and after `clear`). */
  initial: T;
  /** Where drafts are kept. Default `localStorage`. */
  storage?: DraftStorageAdapter;
  /** A draft this returns true for is removed instead of stored. Default: never. */
  isEmpty?: (value: T) => boolean;
  /** Checks a stored value (parsed JSON); return `null` to ignore it. Default: taken as is. */
  parse?: (stored: unknown) => T | null;
  /** Quiet time before an edit is written. Default 300 ms. */
  debounceMs?: number;
}

export interface UsePersistentDraftReturn<T> {
  value: T;
  /** Records an edit. Accepts a value or an updater, like `useState`. */
  setValue: (update: T | ((current: T) => T)) => void;
  /** Back to `initial` and removes the stored draft at once (e.g. after sending). */
  clear: () => void;
}

interface DraftState<T> {
  key: string | null;
  value: T;
  /** Changed by the user since it was read, so it needs writing. */
  dirty: boolean;
}

function readDraft<T>(
  storage: DraftStorageAdapter | null,
  key: string | null,
  parse: ((stored: unknown) => T | null) | undefined,
): T | null {
  if (!storage || !key) return null;
  try {
    const raw = storage.getItem(key);
    if (raw === null) return null;
    const stored: unknown = JSON.parse(raw);
    return parse ? parse(stored) : (stored as T);
  } catch {
    // Blocked storage (private mode, sandboxed frame) or a value that is not JSON.
    return null;
  }
}

function writeDraft<T>(storage: DraftStorageAdapter, key: string, value: T, empty: boolean): void {
  try {
    if (empty) storage.removeItem(key);
    else storage.setItem(key, JSON.stringify(value));
  } catch {
    // Blocked or full storage; the draft then lives only in memory.
  }
}

/**
 * A draft that survives unmounts and reloads: kept per `key` in storage, written a moment after
 * the last edit (and at once when the key changes or the component unmounts). A `null` key keeps
 * the draft in memory only. Storage failures are ignored.
 */
export function usePersistentDraft<T>(
  key: string | null,
  options: UsePersistentDraftOptions<T>,
): UsePersistentDraftReturn<T> {
  const { initial, storage, isEmpty, parse, debounceMs = SAVE_DEBOUNCE_MS } = options;
  const store = useMemo(
    () => storage ?? (typeof localStorage === 'undefined' ? null : localStorage),
    [storage],
  );

  const [state, setState] = useState<DraftState<T>>(() => ({
    key,
    value: readDraft(store, key, parse) ?? initial,
    dirty: false,
  }));
  let current = state;
  if (state.key !== key) {
    current = { key, value: readDraft(store, key, parse) ?? initial, dirty: false };
    setState(current);
  }

  const save = useMemo(
    () =>
      key && store
        ? debounce((value: T, empty: boolean) => writeDraft(store, key, value, empty), debounceMs)
        : null,
    [key, store, debounceMs],
  );

  useEffect(() => () => save?.flush(), [save]);

  useEffect(() => {
    if (state.dirty && state.key === key) save?.(state.value, isEmpty?.(state.value) ?? false);
  }, [state, key, save, isEmpty]);

  const setValue = useCallback((update: T | ((current: T) => T)) => {
    setState((previous) => ({
      key: previous.key,
      value: typeof update === 'function' ? (update as (current: T) => T)(previous.value) : update,
      dirty: true,
    }));
  }, []);

  const clear = useCallback(() => {
    save?.cancel();
    if (store && key) writeDraft(store, key, initial, true);
    setState({ key, value: initial, dirty: false });
  }, [save, store, key, initial]);

  return { value: current.value, setValue, clear };
}
