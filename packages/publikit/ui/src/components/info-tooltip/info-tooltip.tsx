import { type ReactNode } from 'react';
import { Info } from 'lucide-react';
import { cn } from '@publikit/utils';
import { Tooltip, TooltipContent, TooltipTrigger } from '../../parts/tooltip';
import { useUiLabels } from '../../labels/ui-labels-context';

export interface InfoTooltipProps {
  /** Explanatory content shown on hover or focus. */
  children: ReactNode;
  /** Accessible name for the icon-only trigger. */
  label?: string;
  side?: 'top' | 'right' | 'bottom' | 'left';
  className?: string;
  contentClassName?: string;
}

/**
 * Icon-only trigger that reveals a short explanation, for moving long-form
 * guidance out of form bodies and next to the label it belongs to.
 *
 * The trigger sits in running text (a label, a `<p>`) and the explanation may
 * hold paragraphs, so the content renders into `document.body`, not in place:
 * a `<div>` inside a `<p>` is invalid HTML.
 */
export function InfoTooltip({
  children,
  label: labelProp,
  side,
  className,
  contentClassName,
}: InfoTooltipProps) {
  const { moreInformation } = useUiLabels();
  const label = labelProp ?? moreInformation;
  return (
    <Tooltip delay={200}>
      <TooltipTrigger
        type="button"
        aria-label={label}
        className={cn(
          'ms-1 inline-flex shrink-0 items-center justify-center rounded-full align-middle text-muted-foreground transition-colors hover:text-foreground focus:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          className,
        )}
      >
        <Info className="h-4 w-4" />
      </TooltipTrigger>
      <TooltipContent
        container={typeof document === 'undefined' ? undefined : document.body}
        side={side}
        className={cn('max-w-[320px] space-y-2 p-3 text-xs leading-relaxed', contentClassName)}
        sideOffset={6}
      >
        {children}
      </TooltipContent>
    </Tooltip>
  );
}
