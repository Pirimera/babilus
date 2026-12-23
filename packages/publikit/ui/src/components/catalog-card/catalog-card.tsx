import type { ReactNode } from 'react';
import { cn } from '@publikit/utils';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '../../parts/card';

export type CatalogCardAccent = 'success' | 'muted' | 'danger';

export interface CatalogCardProps {
  logo: ReactNode;
  logoFit?: 'cover' | 'icon';
  title: string;
  subtitle?: ReactNode;
  subtitleTone?: 'kicker' | 'plain';
  description?: ReactNode;
  badge?: ReactNode;
  footer?: ReactNode;
  footerEnd?: ReactNode;
  footerHover?: ReactNode;
  actions?: ReactNode;
  accent?: CatalogCardAccent;
  dimmed?: boolean;
  disabled?: boolean;
  onClick?: () => void;
  /** With `onClick`: the card toggles a selection (`aria-pressed`), e.g. a template picker. */
  pressed?: boolean;
  className?: string;
}

const ACCENT_BAR: Record<CatalogCardAccent, string> = {
  success: 'bg-success',
  muted: 'bg-muted-foreground/30 group-hover:bg-primary',
  danger: 'bg-destructive',
};

export function CatalogCard({
  logo,
  logoFit = 'cover',
  title,
  subtitle,
  subtitleTone = 'kicker',
  description,
  badge,
  footer,
  footerEnd,
  footerHover,
  actions,
  accent = 'muted',
  dimmed = false,
  disabled = false,
  onClick,
  pressed,
  className,
}: CatalogCardProps) {
  const clickable = Boolean(onClick) && !disabled;

  return (
    <Card
      className={cn(
        'group relative min-w-0 h-full overflow-hidden border-muted/60 transition-all duration-300',
        clickable &&
          'cursor-pointer hover:-translate-y-1 hover:shadow-xl has-[[data-catalog-card-action]:focus-visible]:ring-2 has-[[data-catalog-card-action]:focus-visible]:ring-ring',
        dimmed
          ? 'bg-card/40 opacity-75 grayscale-[0.5] hover:grayscale-0 hover:opacity-100'
          : 'bg-card hover:border-primary/40',
        disabled && 'pointer-events-none',
        className,
      )}
    >
      <div
        className={cn(
          'absolute top-0 start-0 h-full w-1 transition-all duration-300',
          ACCENT_BAR[accent],
        )}
      />

      <CardHeader className="p-6 pb-2">
        <div className="mb-4 flex items-center justify-between gap-2">
          <div
            className={cn(
              'h-12 w-12 shrink-0 overflow-hidden rounded-xl border border-muted/40 bg-background shadow-inner transition-transform duration-300 group-hover:scale-110',
              logoFit === 'icon'
                ? 'flex items-center justify-center p-2.5 text-primary [&_svg]:size-7'
                : '[&>*]:size-full [&_img]:size-full [&_img]:object-cover',
            )}
          >
            {logo}
          </div>
          {badge ? (
            <div className="flex min-w-0 flex-wrap items-center justify-end gap-1.5">{badge}</div>
          ) : null}
        </div>
        <CardTitle className="line-clamp-1 text-lg transition-colors group-hover:text-primary">
          {clickable ? (
            <button
              type="button"
              data-catalog-card-action=""
              aria-pressed={pressed}
              className="text-start outline-none after:absolute after:inset-0 after:content-['']"
              onClick={onClick}
            >
              {title}
            </button>
          ) : (
            title
          )}
        </CardTitle>
        {subtitle ? (
          <CardDescription
            className={cn(
              'mt-1',
              subtitleTone === 'kicker'
                ? 'text-xs font-semibold uppercase tracking-tighter opacity-50'
                : 'truncate text-sm',
            )}
          >
            {subtitle}
          </CardDescription>
        ) : null}
      </CardHeader>

      {description ? (
        <CardContent className="p-6 pt-2">
          <div className="min-h-[60px] text-sm leading-relaxed text-muted-foreground line-clamp-3">
            {description}
          </div>
        </CardContent>
      ) : null}

      {actions ? (
        <div className="relative z-10 flex min-w-0 flex-wrap items-center gap-1 px-6 pb-2">{actions}</div>
      ) : null}

      {footer || footerEnd || footerHover ? (
        <CardFooter className="flex items-center justify-between gap-2 p-6 pt-0">
          <div className="min-w-0">{footer}</div>
          {footerEnd || footerHover ? (
            <div className="relative z-10 flex shrink-0 items-center gap-1">
              {footerEnd}
              {footerHover ? (
                <div className="translate-x-4 rtl:-translate-x-4 rounded-full bg-primary/5 p-2 text-primary opacity-0 transition-all duration-300 group-hover:translate-x-0 group-hover:opacity-100">
                  {footerHover}
                </div>
              ) : null}
            </div>
          ) : null}
        </CardFooter>
      ) : null}
    </Card>
  );
}

export function CatalogGrid({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'grid min-w-0 grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4',
        className,
      )}
    >
      {children}
    </div>
  );
}
