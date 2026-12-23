import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '@publikit/utils';

export interface AnimatedWidthProps {
  children: ReactNode;
  className?: string;
  contentClassName?: string;
}

/**
 * Animates its width to the measured intrinsic width of its content, so
 * swapping children morphs smoothly instead of jumping (CSS cannot
 * transition `width: auto` between two content sizes).
 */
export function AnimatedWidth({ children, className, contentClassName }: AnimatedWidthProps) {
  const contentRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState<number>();

  useLayoutEffect(() => {
    const node = contentRef.current;
    if (!node) return;
    const observer = new ResizeObserver(() => setWidth(node.offsetWidth));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      data-slot="animated-width"
      className={cn(
        'overflow-hidden transition-[width] duration-500 ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:transition-none',
        className,
      )}
      style={{ width }}
    >
      <div ref={contentRef} className={cn('w-max', contentClassName)}>
        {children}
      </div>
    </div>
  );
}
