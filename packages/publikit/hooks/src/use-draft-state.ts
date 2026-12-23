import { useCallback, useState } from 'react';

export interface UseDraftStateReturn<T> {
  /** The draft value if one is active, otherwise the persisted value. */
  value: T;
  /** Records a local edit. Accepts a value or an updater, like `useState`. */
  setValue: (update: T | ((current: T) => T)) => void;
  /** Drops the local edit so the persisted value shows again. */
  reset: () => void;
  /** Whether a local edit is currently overriding the persisted value. */
  isDirty: boolean;
}

/**
 * Overlays local edits on a persisted value without a syncing effect.
 *
 * The draft is tagged with the `key` it was started from, so whenever the
 * source changes (a different entity, a reopened dialog, a fresh server
 * response) the draft is ignored and the new persisted value shows instead.
 *
 * `persisted` is only read while no draft is active, so callers may build it
 * inline; memoize it if its identity is passed further down the tree.
 */
export function useDraftState<T>(persisted: T, key: unknown): UseDraftStateReturn<T> {
  const [draft, setDraft] = useState<{ key: unknown; value: T } | null>(null);

  const isDirty = draft !== null && draft.key === key;
  const value = isDirty ? draft.value : persisted;

  const setValue = useCallback(
    (update: T | ((current: T) => T)) => {
      setDraft((current) => {
        const base = current && current.key === key ? current.value : persisted;
        return {
          key,
          value: typeof update === 'function' ? (update as (current: T) => T)(base) : update,
        };
      });
    },
    [key, persisted],
  );

  const reset = useCallback(() => setDraft(null), []);

  return { value, setValue, reset, isDirty };
}
