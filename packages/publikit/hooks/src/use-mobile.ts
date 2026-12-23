import { useMediaQuery } from './use-media-query';

export const MOBILE_BREAKPOINT = 768;

export interface UseIsMobileOptions {
  /** Pixel breakpoint below which the viewport is considered mobile. */
  breakpoint?: number;
  /** Value returned during SSR and before the first browser measurement. */
  defaultValue?: boolean;
}

function getMobileMediaQuery(breakpoint: number): string {
  return `(max-width: ${breakpoint - 1}px)`;
}

export function useIsMobile({
  breakpoint = MOBILE_BREAKPOINT,
  defaultValue = false,
}: UseIsMobileOptions = {}): boolean {
  return useMediaQuery(getMobileMediaQuery(breakpoint), { defaultValue });
}
