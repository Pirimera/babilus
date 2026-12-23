/**
 * @publikit/ui/testing — jsdom setup for tests that render `@publikit/ui`.
 *
 * Call `installUiSdkDomStubs()` once from a Vitest setup file.
 *
 * @packageDocumentation
 */

declare global {
  var __UI_SDK_STRICT__: boolean | undefined;
}

const noop = (): void => undefined;

class NoopResizeObserver implements ResizeObserver {
  observe = noop;
  unobserve = noop;
  disconnect = noop;
}

/** jsdom has no IntersectionObserver; `LiveTimestamp` and infinite scroll observe with it. Never intersects. */
class NoopIntersectionObserver implements IntersectionObserver {
  readonly root = null;
  readonly rootMargin = '0px';
  readonly scrollMargin = '0px';
  readonly thresholds: readonly number[] = [];
  observe = noop;
  unobserve = noop;
  disconnect = noop;
  takeRecords = (): IntersectionObserverEntry[] => [];
}

/** jsdom has no `matchMedia`; `useIsMobile` (drawers) reads it. Nothing matches. */
function noMatchMedia(query: string): MediaQueryList {
  return {
    matches: false,
    media: query,
    onchange: null,
    addEventListener: noop,
    removeEventListener: noop,
    addListener: noop,
    removeListener: noop,
    dispatchEvent: () => false,
  };
}

/**
 * Fills the jsdom gaps UI SDK popups need (Popover API, Web Animations, hit
 * testing), adds an inert `IntersectionObserver` and `matchMedia`, and turns UI SDK
 * development warnings into test failures. Top-layer stacking and placement
 * are not emulated — verify those in a real browser.
 */
export function installUiSdkDomStubs(): void {
  globalThis.__UI_SDK_STRICT__ = true;

  // Assigned, not `??=`: jsdom ships some of these without the behavior UI SDK reads.
  HTMLElement.prototype.showPopover = noop;
  HTMLElement.prototype.hidePopover = noop;
  Element.prototype.getAnimations = () => [];
  Element.prototype.scrollIntoView = noop;
  Element.prototype.checkVisibility = () => true;
  Element.prototype.getClientRects = () => [] as unknown as DOMRectList;
  document.elementFromPoint = () => null;
  document.elementsFromPoint = () => [];
  globalThis.ResizeObserver ??= NoopResizeObserver;
  globalThis.IntersectionObserver ??= NoopIntersectionObserver;
  window.matchMedia ??= noMatchMedia;

  const style = document.createElement('style');
  style.textContent = '[popover] { display: block !important }';
  document.head.append(style);
}
