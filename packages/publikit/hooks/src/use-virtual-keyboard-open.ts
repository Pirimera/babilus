import { useSyncExternalStore } from 'react';

/**
 * How much of the layout viewport the visual viewport must lose before it
 * counts as an on-screen keyboard (browser toolbars collapsing stay below it).
 */
const KEYBOARD_MIN_HEIGHT_PX = 150;

function subscribe(onStoreChange: () => void): () => void {
  const viewport = typeof window === 'undefined' ? undefined : window.visualViewport;
  if (!viewport) return () => undefined;
  viewport.addEventListener('resize', onStoreChange);
  return () => viewport.removeEventListener('resize', onStoreChange);
}

function getSnapshot(): boolean {
  const viewport = window.visualViewport;
  if (!viewport) return false;
  // `height * scale`: pinch zoom shrinks the visual viewport too, but not its scaled height.
  return window.innerHeight - viewport.height * viewport.scale > KEYBOARD_MIN_HEIGHT_PX;
}

function getServerSnapshot(): boolean {
  return false;
}

/**
 * Whether an on-screen keyboard covers part of the page, read from the visual
 * viewport. Always `false` without `window.visualViewport` (and on the server).
 */
export function useVirtualKeyboardOpen(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
