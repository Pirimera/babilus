import { useState, useCallback, type ReactNode } from 'react';
import { cn } from '@publikit/utils';

export interface BlurImageClassNames {
  root?: string;
  placeholder?: string;
  image?: string;
  fallback?: string;
}

export interface BlurImageProps {
  /** Main image URL. Empty / missing + no `fallback` renders nothing. */
  src?: string;
  /** Low-quality placeholder shown blurred until the main image loads. */
  lqipSrc?: string;
  alt: string;
  srcSet?: string;
  sizes?: string;
  className?: string;
  containerClassName?: string;
  classNames?: BlurImageClassNames;
  /** Shown when `src` is missing or the image fails to load. */
  fallback?: ReactNode;
  /** Surface behind `fallback` (ignored when `fallback` is omitted). */
  showFallbackBg?: boolean;
}

export function BlurImage({
  src,
  lqipSrc,
  alt,
  srcSet,
  sizes,
  className,
  containerClassName,
  classNames,
  fallback,
  showFallbackBg = true,
}: BlurImageProps) {
  const [isLoaded, setIsLoaded] = useState(false);
  const [hasError, setHasError] = useState(false);

  const handleLoad = useCallback(() => {
    setIsLoaded(true);
  }, []);

  const handleError = useCallback(() => {
    setHasError(true);
    setIsLoaded(true);
  }, []);

  const showFallback = hasError || !src;

  if (showFallback) {
    if (!fallback) return null;
    return (
      <div
        className={cn(
          'flex items-center justify-center',
          showFallbackBg && 'bg-surface-2',
          classNames?.fallback,
          classNames?.root,
          containerClassName,
          className,
        )}
        data-slot="blur-image-fallback"
      >
        {fallback}
      </div>
    );
  }

  const useLqip = Boolean(lqipSrc);

  return (
    <div
      className={cn('relative h-full w-full overflow-hidden', classNames?.root, containerClassName)}
      data-slot="blur-image"
      data-loaded={isLoaded}
    >
      {useLqip ? (
        <img
          src={lqipSrc}
          alt=""
          aria-hidden="true"
          className={cn(
            'absolute inset-0 h-full w-full object-cover',
            'scale-110 blur-lg transition-opacity duration-300',
            isLoaded ? 'opacity-0' : 'opacity-100',
            classNames?.placeholder,
            className,
          )}
          data-slot="blur-image-placeholder"
        />
      ) : null}

      <img
        src={src}
        srcSet={srcSet}
        sizes={srcSet ? sizes : undefined}
        alt={alt}
        loading="lazy"
        decoding="async"
        onLoad={handleLoad}
        onError={handleError}
        className={cn(
          'h-full w-full object-cover',
          useLqip && 'transition-opacity duration-300',
          useLqip ? (isLoaded ? 'opacity-100' : 'opacity-0') : undefined,
          classNames?.image,
          className,
        )}
        data-slot="blur-image-img"
      />
    </div>
  );
}
