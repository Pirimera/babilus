import { useState, type ComponentProps, type CSSProperties, type ReactNode, type Ref } from 'react';
import { useUiLabels } from '../../labels/ui-labels-context';
import { PanelRightClose, PanelRightOpen, X } from 'lucide-react';
import { useIsMobile } from '@publikit/hooks';
import { cn } from '@publikit/utils';
import { Drawer, DrawerContent, DrawerHeader, DrawerTitle } from '../../parts/drawer';
import { Button } from '../../parts/button';
import { ScrollArea } from '../../parts/scroll-area';
import { Tooltip, TooltipContent, TooltipTrigger } from '../../parts/tooltip';
import {
  persistExpandableDrawerPreference,
  readExpandableDrawerPreference,
} from './expandable-drawer-preference';

export interface ExpandableDrawerLayout {
  expanded: boolean;
  /** True when the drawer is expanded and there is room for a two-column body. */
  wide: boolean;
}

/** Header control names; each falls back to the host's `UiLabels` expand / collapse / close. */
export interface ExpandableDrawerLabels {
  expand?: string;
  collapse?: string;
  close?: string;
}

export type ExpandableDrawerSlot = ReactNode | ((layout: ExpandableDrawerLayout) => ReactNode);

export interface ExpandableDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  storageKey: string;
  expanded?: boolean;
  onExpandedChange?: (expanded: boolean) => void;
  titleSrOnly?: boolean;
  headerContent?: ReactNode;
  /** Actions before the expand control (e.g. watch). */
  headerActions?: ReactNode;
  /** Actions between expand and close (e.g. delete). */
  headerEndActions?: ReactNode;
  footer?: ReactNode;
  children: ExpandableDrawerSlot;
  aside?: ExpandableDrawerSlot;
  /** Wrap the main pane in ScrollArea. Defaults to true. */
  mainScroll?: boolean;
  /** Wrap the aside pane in ScrollArea. Defaults to true. */
  asideScroll?: boolean;
  defaultExpanded?: boolean;
  showHeader?: boolean;
  labels?: ExpandableDrawerLabels;
  className?: string;
  bodyClassName?: string;
  mainClassName?: string;
  asideClassName?: string;
  /** An outside press closes the drawer. Defaults to true; a detail panel beside a list turns it off so picking another item switches instead. */
  closeOnOutsidePress?: boolean;
  /** Where focus goes when the drawer opens: `'none'` keeps it where it is (a panel opened by pointer beside a list). Defaults to the drawer. */
  initialFocus?: ComponentProps<typeof DrawerContent>['initialFocus'];
  /** Where focus goes when the drawer closes: an element, a selector or a function returning one. Defaults to what had focus before it opened. */
  finalFocus?: ComponentProps<typeof DrawerContent>['finalFocus'];
  /** The drawer's panel, e.g. the `layer` of a shortcut that belongs to the drawer. */
  contentRef?: Ref<HTMLDivElement>;
}

function resolveSlot(
  slot: ExpandableDrawerSlot | undefined,
  layout: ExpandableDrawerLayout,
): ReactNode {
  if (typeof slot === 'function') return slot(layout);
  return slot;
}

export function ExpandableDrawer({
  open,
  onOpenChange,
  title,
  storageKey,
  expanded: expandedProp,
  onExpandedChange,
  titleSrOnly = true,
  headerContent,
  headerActions,
  headerEndActions,
  footer,
  children,
  aside,
  mainScroll = true,
  asideScroll = true,
  defaultExpanded = false,
  showHeader = true,
  labels,
  className,
  bodyClassName,
  mainClassName,
  asideClassName,
  closeOnOutsidePress = true,
  initialFocus,
  finalFocus,
  contentRef,
}: ExpandableDrawerProps) {
  const isMobile = useIsMobile();
  const [uncontrolledExpanded, setUncontrolledExpanded] = useState(() =>
    defaultExpanded ? true : readExpandableDrawerPreference(storageKey),
  );
  const expanded = expandedProp ?? uncontrolledExpanded;
  const wide = expanded && !isMobile;
  const layout: ExpandableDrawerLayout = { expanded, wide };
  const resolvedAside = resolveSlot(aside, layout);
  const resolvedChildren = resolveSlot(children, layout);
  const showSplit = wide && resolvedAside != null;
  const baseLabels = useUiLabels();
  const expandToggleLabel = expanded
    ? (labels?.collapse ?? baseLabels.collapse)
    : (labels?.expand ?? baseLabels.expand);

  /**
   * ExpandableDrawer is an inline-end panel (right in LTR, left in RTL). Keep swipe/close on that axis even on
   * narrow viewports so it never grows a top handle or dismisses downward.
   * Use a concrete max-width (not `none`) so width can interpolate on expand/collapse.
   * Expanded width subtracts nest gap twice so the open edge also clears the main card
   * (the end inset already includes one nest; the second frees the start edge).
   */
  const expandedWidth = isMobile
    ? 'calc(100vw - var(--drawer-inset-start) - var(--drawer-inset-end) - var(--drawer-nest-gap, 0px))'
    : 'calc(100vw - var(--layout-rail-width, 0px) - var(--layout-shell-inset, 0.625rem) - (2 * var(--drawer-nest-gap, 0px)))';
  const expandedStyle: (CSSProperties & Record<string, string>) | undefined = expanded
    ? {
        '--drawer-content-width': expandedWidth,
        '--drawer-content-max-width': expandedWidth,
      }
    : undefined;

  const toggleExpanded = () => {
    const next = !expanded;
    if (expandedProp === undefined) {
      setUncontrolledExpanded(next);
    }
    onExpandedChange?.(next);
    persistExpandableDrawerPreference(storageKey, next);
  };

  const mainPane = mainScroll ? (
    <ScrollArea
      className={cn('min-h-0 min-w-0 flex-1', mainClassName)}
      fade
      viewportClassName="rounded-none"
      contentClassName="min-h-full"
    >
      {resolvedChildren}
    </ScrollArea>
  ) : (
    <div className={cn('flex min-h-0 min-w-0 flex-1 flex-col', mainClassName)}>
      {resolvedChildren}
    </div>
  );

  const asidePane = asideScroll ? (
    <ScrollArea className="h-full" fade viewportClassName="rounded-none" contentClassName="min-h-full">
      {resolvedAside}
    </ScrollArea>
  ) : (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">{resolvedAside}</div>
  );

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      side="end"
      showSwipeHandle={false}
      closeOnOutsidePress={closeOnOutsidePress}
    >
      <DrawerContent
        style={expandedStyle}
        className={cn(
          // Match shell overlay chrome (e.g. user menu): frosted popover surface.
          'flex flex-col border-border bg-foreground/5 p-0 backdrop-blur-xl [--bleed:0] [--drawer-bleed-background:transparent]',
          className,
        )}
        contentClassName="overflow-hidden"
        showCloseButton={false}
        initialFocus={initialFocus}
        finalFocus={finalFocus}
        ref={contentRef}
      >
        {showHeader ? (
          <DrawerHeader className="z-10 shrink-0 border-b border-border bg-transparent px-5 py-3.5">
            <div className="flex items-start gap-3">
              <div className="min-w-0 flex-1 space-y-1">
                <DrawerTitle
                  className={
                    titleSrOnly
                      ? 'sr-only'
                      : 'min-w-0 text-balance break-words leading-8'
                  }
                >
                  {title}
                </DrawerTitle>
                {headerContent}
              </div>
              <div className="flex h-8 shrink-0 items-center gap-0.5">
                {headerActions}
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8"
                        onClick={toggleExpanded}
                        aria-label={expandToggleLabel}
                        aria-pressed={expanded}
                      >
                        {expanded ? (
                          <PanelRightClose className="h-4 w-4 rtl:-scale-x-100" />
                        ) : (
                          <PanelRightOpen className="h-4 w-4 rtl:-scale-x-100" />
                        )}
                      </Button>
                    }
                  />
                  <TooltipContent>{expandToggleLabel}</TooltipContent>
                </Tooltip>
                {headerEndActions}
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8"
                  onClick={() => onOpenChange(false)}
                  aria-label={labels?.close ?? baseLabels.close}
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>
            </div>
          </DrawerHeader>
        ) : title ? (
          <DrawerTitle className="sr-only">{title}</DrawerTitle>
        ) : null}

        <div className={cn('flex min-h-0 flex-1 flex-col', bodyClassName)}>
          {showSplit ? (
            <div className="flex min-h-0 flex-1 overflow-hidden">
              {mainPane}
              <aside
                className={cn(
                  // Shown whenever `showSplit` — do not gate on `lg` or lists vanish while
                  // `wide` already hid the collapsed single-column copy.
                  'flex h-full min-h-0 w-[min(22rem,42%)] shrink-0 flex-col animate-in fade-in duration-300 overflow-hidden border-s border-border bg-muted/10 xl:w-[24rem]',
                  asideClassName,
                )}
              >
                {asidePane}
              </aside>
            </div>
          ) : (
            mainPane
          )}
          {footer ? (
            <div className="shrink-0 border-t border-border bg-transparent px-5 py-3">{footer}</div>
          ) : null}
        </div>
      </DrawerContent>
    </Drawer>
  );
}

export interface DrawerSectionProps {
  title: string;
  action?: ReactNode;
  hint?: ReactNode;
  className?: string;
  children: ReactNode;
}

export function DrawerSection({
  title,
  action,
  hint,
  className,
  children,
}: DrawerSectionProps) {
  return (
    <section className={cn('flex flex-col gap-3', className)}>
      <div className="flex min-h-7 items-center justify-between gap-2">
        <div className="flex items-baseline gap-2">
          <h3 className="text-sm font-medium text-foreground">{title}</h3>
          {hint ? <span className="text-xs text-muted-foreground/70">{hint}</span> : null}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}
