import { useEffect, useEffectEvent, useState, type RefCallback } from 'react';

export interface UseIntersectionLoadMoreOptions {
  /** Called when the sentinel comes into view and another page can be loaded. */
  onLoadMore: () => void;
  /** Whether more data can be loaded */
  hasNextPage: boolean;
  /** Whether currently fetching */
  isFetchingNextPage: boolean;
  /** Root margin for intersection observer */
  rootMargin?: string;
  /** Threshold for intersection */
  threshold?: number;
  /** Enable/disable the hook */
  enabled?: boolean;
  /** Custom root element for IntersectionObserver (e.g., ScrollArea viewport) */
  root?: HTMLElement | null;
}

export interface UseIntersectionLoadMoreReturn {
  /** Callback ref for the sentinel element. */
  sentinelRef: RefCallback<HTMLElement | null>;
}

/**
 * Headless infinite-load behaviour using IntersectionObserver.
 */
export function useIntersectionLoadMore({
  onLoadMore,
  hasNextPage,
  isFetchingNextPage,
  rootMargin = '200px',
  threshold = 0,
  enabled = true,
  root,
}: UseIntersectionLoadMoreOptions): UseIntersectionLoadMoreReturn {
  const [sentinelElement, setSentinelElement] = useState<HTMLElement | null>(null);
  const canLoadMore = enabled && hasNextPage && !isFetchingNextPage;

  const loadMore = useEffectEvent(() => onLoadMore());

  // Observing only while a page can be loaded means a new observer starts when
  // a fetch settles. An observer reports its target's state once on start, so a
  // sentinel still in view after a short page asks for the next one.
  useEffect(() => {
    if (!canLoadMore || !sentinelElement) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[entries.length - 1]?.isIntersecting) loadMore();
      },
      { root: root ?? null, rootMargin, threshold },
    );
    observer.observe(sentinelElement);

    return () => observer.disconnect();
  }, [canLoadMore, sentinelElement, root, rootMargin, threshold]);

  return {
    sentinelRef: setSentinelElement,
  };
}
