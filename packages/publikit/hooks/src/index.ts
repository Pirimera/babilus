/**
 * @publikit/hooks - Generic React hooks
 *
 * @packageDocumentation
 */

export { useMediaQuery } from './use-media-query';
export type { UseMediaQueryOptions } from './use-media-query';

export { useIsMobile, MOBILE_BREAKPOINT } from './use-mobile';

export { useVirtualKeyboardOpen } from './use-virtual-keyboard-open';
export type { UseIsMobileOptions } from './use-mobile';

export { useIntersectionLoadMore } from './use-intersection-load-more';
export type {
  UseIntersectionLoadMoreOptions,
  UseIntersectionLoadMoreReturn,
} from './use-intersection-load-more';

export { usePullToRefresh } from './use-pull-to-refresh';
export type { UsePullToRefreshOptions, UsePullToRefreshReturn } from './use-pull-to-refresh';

export { useNow } from './use-now';
export type { UseNowOptions } from './use-now';

export { useLiveTimestamp } from './use-live-timestamp';

export { useElapsedSeconds } from './use-elapsed-seconds';

export { useLatestRef } from './use-latest-ref';

export { useDraftState } from './use-draft-state';
export type { UseDraftStateReturn } from './use-draft-state';

export { usePersistentDraft } from './use-persistent-draft';
export type {
  DraftStorageAdapter,
  UsePersistentDraftOptions,
  UsePersistentDraftReturn,
} from './use-persistent-draft';

export { useResetOnChange } from './use-reset-on-change';

export type { ScrollAxis } from './scroll-axis';

export { useScrollOverflow } from './use-scroll-overflow';
export type { UseScrollOverflowOptions, UseScrollOverflowReturn } from './use-scroll-overflow';

export { useScrollRestoration } from './use-scroll-restoration';
export type { ScrollStorageAdapter, UseScrollRestorationOptions } from './use-scroll-restoration';
