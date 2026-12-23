import {
  useCallback,
  useEffect,
  useState,
  type ComponentType,
  type ReactNode,
} from 'react';
import { useLatestRef } from '@publikit/hooks';
import { cn } from '@publikit/utils';
import {
  Toolbar as ToolbarPrimitive,
  ToolbarButton,
  ToolbarSeparator,
} from '@ui-sdk/react/toolbar';
import { GripVertical } from 'lucide-react';
import {
  clampDraggablePosition,
  type DraggableInsetsInput,
  type DraggableObstacle,
} from './draggable-geometry';
import { useDraggablePosition } from './use-draggable-position';
import { buttonVariants } from '../../parts/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../../parts/dropdown-menu';
import { Tooltip, TooltipContent, TooltipTrigger } from '../../parts/tooltip';
import { useComponentLabels } from '../../labels/ui-labels-context';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type FloatingToolbarOrientation = 'horizontal' | 'vertical';

export type FloatingToolbarIcon = ComponentType<{ className?: string }>;

export type FloatingToolbarActionItem = {
  type?: 'action';
  id: string;
  label: string;
  icon: FloatingToolbarIcon;
  onClick?: () => void;
  disabled?: boolean;
  active?: boolean;
  'data-testid'?: string;
};

export type FloatingToolbarSeparatorItem = {
  type: 'separator';
  id?: string;
};

export type FloatingToolbarCustomItem = {
  type: 'custom';
  id: string;
  content: ReactNode;
};

/**
 * Flyout group: face button activates the last/active child;
 * chevron opens a submenu of all children.
 */
export type FloatingToolbarGroupItem = {
  type: 'group';
  id: string;
  label: string;
  items: FloatingToolbarActionItem[];
  /** Face icon when no child is active and none has been picked yet. */
  defaultId?: string;
  'data-testid'?: string;
};

export type FloatingToolbarItem =
  | FloatingToolbarActionItem
  | FloatingToolbarSeparatorItem
  | FloatingToolbarCustomItem
  | FloatingToolbarGroupItem;

export type FloatingToolbarLabels = {
  /** Accessible name of the toolbar. Default: `FloatingToolbar`. */
  toolbar?: string;
  move?: string;
};

export type FloatingToolbarClassNames = {
  root?: string;
  item?: string;
  icon?: string;
  handle?: string;
  separator?: string;
  group?: string;
  menuItem?: string;
};

/** Drop target that can change orientation when the toolbar is released over it. */
export type FloatingToolbarOrientationDropZone = {
  /**
   * Fixed target orientation, or `toggle` to flip horizontal ↔ vertical
   * when released over the zone.
   */
  orientation: FloatingToolbarOrientation | 'toggle';
  /** Pointer-based hit (optional when `intersectsElement` is provided). */
  containsPoint?: (clientX: number, clientY: number) => boolean;
  /**
   * Prefer this for floating toolbars: true when any part of the dragged
   * toolbar overlaps the dock (handle may not reach the dock when vertical).
   */
  intersectsElement?: (element: HTMLElement) => boolean;
};

export interface FloatingToolbarProps {
  items: FloatingToolbarItem[];
  orientation?: FloatingToolbarOrientation;
  floating?: boolean;
  draggable?: boolean;
  storageKey?: string;
  labels?: FloatingToolbarLabels;
  className?: string;
  classNames?: FloatingToolbarClassNames;
  'data-testid'?: string;
  onDraggingChange?: (dragging: boolean) => void;
  onDragMove?: (point: {
    clientX: number;
    clientY: number;
    element: HTMLElement;
  }) => void;
  onOrientationChange?: (orientation: FloatingToolbarOrientation) => void;
  /** While dragging the handle, release over a zone to snap orientation. */
  orientationDropZones?: FloatingToolbarOrientationDropZone[];
  /**
   * Extra clamp insets. Number or partial per-edge overrides; defaults to 12.
   */
  dragInsets?: DraggableInsetsInput;
  /**
   * Parent-local regions the toolbar must not cover (e.g. undo/redo + zoom chips).
   * Empty space between obstacles stays draggable.
   */
  dragObstacles?: readonly DraggableObstacle[];
  /** Gap kept between the toolbar and each obstacle. Default 8. */
  dragObstacleGap?: number;
}

// ---------------------------------------------------------------------------
// Orientation storage (separate from position key used by the hook)
// ---------------------------------------------------------------------------

const MARGIN = 12;

function orientationStorageKey(storageKey: string) {
  return `${storageKey}:orientation`;
}

function readStoredOrientation(storageKey?: string): FloatingToolbarOrientation | null {
  if (!storageKey) return null;
  try {
    const dedicated = localStorage.getItem(orientationStorageKey(storageKey));
    if (dedicated === 'horizontal' || dedicated === 'vertical') return dedicated;

    // Legacy combined blob: { x, y, orientation }
    const raw = localStorage.getItem(storageKey);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { orientation?: unknown };
    if (parsed.orientation === 'horizontal' || parsed.orientation === 'vertical') {
      localStorage.setItem(orientationStorageKey(storageKey), parsed.orientation);
      return parsed.orientation;
    }
  } catch {
    // ignore
  }
  return null;
}

function writeStoredOrientation(storageKey: string, orientation: FloatingToolbarOrientation) {
  try {
    localStorage.setItem(orientationStorageKey(storageKey), orientation);
  } catch {
    // ignore
  }
}

function isActionItem(item: FloatingToolbarItem): item is FloatingToolbarActionItem {
  return item.type !== 'separator' && item.type !== 'custom' && item.type !== 'group';
}

function resolveGroupFace(
  group: FloatingToolbarGroupItem,
  lastId: string | undefined,
): FloatingToolbarActionItem {
  const active = group.items.find((entry) => entry.active);
  if (active) return active;
  if (lastId) {
    const last = group.items.find((entry) => entry.id === lastId);
    if (last) return last;
  }
  if (group.defaultId) {
    const fallback = group.items.find((entry) => entry.id === group.defaultId);
    if (fallback) return fallback;
  }
  return group.items[0];
}

function ToolbarGroupControl({
  group,
  isVertical,
  classNames,
}: {
  group: FloatingToolbarGroupItem;
  isVertical: boolean;
  classNames?: FloatingToolbarClassNames;
}) {
  const [lastId, setLastId] = useState<string | undefined>(group.defaultId);
  const activeChildId = group.items.find((entry) => entry.active)?.id;
  // Keep face in sync when a child is activated externally (e.g. keyboard shortcut).
  if (activeChildId && activeChildId !== lastId) {
    setLastId(activeChildId);
  }

  const face = resolveGroupFace(group, activeChildId ?? lastId);
  if (!face) return null;

  const FaceIcon = face.icon;
  const groupActive = group.items.some((entry) => entry.active);

  const activate = (item: FloatingToolbarActionItem) => {
    setLastId(item.id);
    item.onClick?.();
  };

  return (
    <div
      className={cn('group/tg relative h-8 w-8 shrink-0', classNames?.group)}
      data-testid={group['data-testid']}
    >
      <Tooltip>
        <TooltipTrigger
          render={
            <ToolbarButton
              className={cn(
                buttonVariants({ variant: 'ghost', size: 'icon' }),
                'h-8 w-8 rounded-lg transition-all duration-200',
                'hover:bg-muted hover:text-foreground',
                'group-hover/tg:bg-muted group-hover/tg:text-foreground',
                groupActive &&
                  'bg-accent text-accent-foreground shadow-sm hover:bg-accent hover:text-accent-foreground group-hover/tg:bg-accent group-hover/tg:text-accent-foreground',
                classNames?.item,
              )}
              onClick={() => activate(face)}
              disabled={face.disabled}
              aria-label={face.label}
              data-testid={face['data-testid']}
            >
              <FaceIcon className={cn('h-4 w-4', classNames?.icon)} />
            </ToolbarButton>
          }
        />
        <TooltipContent side={isVertical ? 'right' : 'top'} className="text-xs">
          {face.label}
        </TooltipContent>
      </Tooltip>

      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <ToolbarButton
              className={cn(
                'absolute inset-0 z-[1] cursor-pointer bg-transparent',
                // Keep hit area; do not paint a fill that hides the icon / corner mark.
                'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring focus-visible:ring-inset rounded-lg',
                // Corner-only hit target — rest passes through to the face button.
                isVertical
                  ? '[clip-path:polygon(55%_55%,100%_55%,100%_100%,55%_100%)]'
                  : '[clip-path:polygon(55%_0,100%_0,100%_45%,55%_45%)]',
              )}
              aria-label={group.label}
              title={group.label}
            />
          }
        />
        <DropdownMenuContent
          side={isVertical ? 'right' : 'top'}
          sideOffset={8}
          align="end"
          className="min-w-36 rounded-xl border-border/50 bg-background/95 p-1.5 shadow-lg backdrop-blur-xl"
        >
          {group.items.map((item) => {
            const ItemIcon = item.icon;
            return (
              <DropdownMenuItem
                key={item.id}
                disabled={item.disabled}
                className={cn(
                  'cursor-pointer gap-2 rounded-lg py-2 transition-colors',
                  item.active && 'bg-accent text-accent-foreground font-medium',
                  classNames?.menuItem,
                )}
                onSelect={() => activate(item)}
                data-testid={item['data-testid']}
              >
                <ItemIcon className="h-4 w-4 shrink-0 opacity-70" />
                <span>{item.label}</span>
              </DropdownMenuItem>
            );
          })}
        </DropdownMenuContent>
      </DropdownMenu>

      {/* Affinity/Photoshop corner mark — vertical: bottom-right; horizontal: top-right. */}
      <span
        aria-hidden
        className={cn(
          'pointer-events-none absolute z-[2] h-[6px] w-[6px] border-[1.5px] transition-colors',
          isVertical
            ? 'bottom-[2px] right-[2px] border-l-0 border-t-0'
            : 'right-[2px] top-[2px] border-b-0 border-l-0',
          groupActive
            ? 'border-accent-foreground'
            : 'border-foreground group-hover/tg:border-foreground',
        )}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

const NO_DRAG_OBSTACLES: readonly DraggableObstacle[] = [];

function zoneHitsDrag(
  zone: FloatingToolbarOrientationDropZone,
  point: { clientX: number; clientY: number; element: HTMLElement },
): boolean {
  if (zone.intersectsElement?.(point.element)) return true;
  if (zone.containsPoint?.(point.clientX, point.clientY)) return true;
  return false;
}

export function FloatingToolbar({
  items,
  orientation: orientationProp,
  floating = false,
  draggable = false,
  storageKey,
  labels: labelsProp,
  className,
  classNames,
  'data-testid': dataTestId,
  onDraggingChange,
  onDragMove,
  onOrientationChange,
  orientationDropZones,
  dragInsets = MARGIN,
  dragObstacles = NO_DRAG_OBSTACLES,
  dragObstacleGap = 8,
}: FloatingToolbarProps) {
  const labels = useComponentLabels('floatingToolbar', labelsProp);
  const movable = floating || draggable;
  // Drag handlers stay stable across renders and read the latest props here.
  const dropZonesRef = useLatestRef(orientationDropZones);
  const onOrientationChangeRef = useLatestRef(onOrientationChange);
  const dragInsetsRef = useLatestRef(dragInsets);
  const dragObstaclesRef = useLatestRef(dragObstacles);
  const dragObstacleGapRef = useLatestRef(dragObstacleGap);

  const [orientationState, setOrientationState] = useState<FloatingToolbarOrientation>(
    () => orientationProp ?? readStoredOrientation(storageKey) ?? 'horizontal',
  );
  const orientation = orientationProp ?? orientationState;
  const isVertical = orientation === 'vertical';
  const orientationRef = useLatestRef(orientation);

  const getDefaultPosition = useCallback(
    (element: HTMLElement, parent: HTMLElement) => {
      const insets = dragInsetsRef.current;
      const obstacles = dragObstaclesRef.current;
      const gap = dragObstacleGapRef.current;
      if (orientation === 'vertical') {
        return clampDraggablePosition(
          typeof insets === 'number' ? insets : (insets.left ?? MARGIN),
          Math.round((parent.clientHeight - element.offsetHeight) / 2),
          element,
          parent,
          insets,
          obstacles,
          gap,
        );
      }
      return clampDraggablePosition(
        Math.round((parent.clientWidth - element.offsetWidth) / 2),
        parent.clientHeight - element.offsetHeight - MARGIN,
        element,
        parent,
        insets,
        obstacles,
        gap,
      );
    },
    [orientation, dragInsetsRef, dragObstaclesRef, dragObstacleGapRef],
  );

  const setOrientation = useCallback(
    (next: FloatingToolbarOrientation) => {
      if (orientationProp === undefined) {
        setOrientationState(next);
      }
      if (storageKey) writeStoredOrientation(storageKey, next);
    },
    [orientationProp, storageKey],
  );

  useEffect(() => {
    onOrientationChangeRef.current?.(orientation);
  }, [orientation, onOrientationChangeRef]);

  const handleDragEnd = useCallback(
    (point: { clientX: number; clientY: number; element: HTMLElement }) => {
      const zones = dropZonesRef.current;
      const hit = zones?.find((zone) => zoneHitsDrag(zone, point));
      if (!hit) return;
      const next: FloatingToolbarOrientation =
        hit.orientation === 'toggle'
          ? orientationRef.current === 'vertical'
            ? 'horizontal'
            : 'vertical'
          : hit.orientation;
      if (next === orientationRef.current) return;
      setOrientation(next);
      // The spot it was dropped on belongs to the old orientation: the new one
      // starts from its default position.
      return false;
    },
    [setOrientation, dropZonesRef, orientationRef],
  );

  const { ref, position, style, dragging, handleProps } = useDraggablePosition({
    enabled: movable,
    storageKey: movable ? storageKey : undefined,
    margin: dragInsets,
    obstacles: dragObstacles,
    obstacleGap: dragObstacleGap,
    getDefaultPosition,
    onDraggingChange,
    onDragMove,
    onDragEnd: handleDragEnd,
  });

  const moveLabel = labels.move;

  return (
    <ToolbarPrimitive
      ref={ref}
      orientation={orientation}
      aria-label={labels.toolbar}
      className={cn(
        'flex items-center',
        floating &&
          'rounded-xl border border-border/50 bg-background/80 p-1.5 shadow-lg backdrop-blur-xl',
        isVertical ? 'flex-col gap-1' : 'flex-row gap-1',
        movable && 'pointer-events-auto z-10',
        dragging && 'select-none',
        movable && position == null && 'invisible',
        classNames?.root,
        className,
      )}
      style={movable ? style : undefined}
      data-testid={dataTestId}
    >
      {draggable && (
        <div className="flex shrink-0 items-center justify-center rounded-md bg-muted/40 p-0.5">
          <ToolbarButton
            className={cn(
              'flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[4px] text-muted-foreground/60 transition-colors',
              'cursor-grab touch-none hover:bg-background hover:text-foreground hover:shadow-sm',
              dragging && 'cursor-grabbing bg-background text-foreground shadow-sm',
              classNames?.handle,
            )}
            aria-label={moveLabel}
            title={moveLabel}
            {...handleProps}
          >
            <GripVertical
              className={cn('h-3.5 w-3.5', isVertical && 'rotate-90')}
            />
          </ToolbarButton>
        </div>
      )}

      {items.map((item, index) => {
        if (item.type === 'separator') {
          return (
            <ToolbarSeparator
              key={item.id ?? `separator-${index}`}
              className={cn(
                'bg-border/60',
                isVertical ? 'mx-1 h-px w-6' : 'my-1 h-6 w-px',
                classNames?.separator,
              )}
            />
          );
        }

        if (item.type === 'custom') {
          return <div key={item.id}>{item.content}</div>;
        }

        if (item.type === 'group') {
          if (item.items.length === 0) return null;
          return (
            <ToolbarGroupControl
              key={item.id}
              group={item}
              isVertical={isVertical}
              classNames={classNames}
            />
          );
        }

        if (!isActionItem(item)) return null;

        const Icon = item.icon;
        return (
          <Tooltip key={item.id}>
            <TooltipTrigger
              render={
                <ToolbarButton
                  className={cn(
                    buttonVariants({ variant: 'ghost', size: 'icon' }),
                    'h-8 w-8 shrink-0 rounded-lg transition-all duration-200 hover:bg-muted hover:text-foreground',
                    item.active && 'bg-accent text-accent-foreground shadow-sm',
                    classNames?.item,
                  )}
                  onClick={item.onClick}
                  disabled={item.disabled}
                  aria-label={item.label}
                  data-testid={item['data-testid']}
                >
                  <Icon className={cn('h-4 w-4', classNames?.icon)} />
                </ToolbarButton>
              }
            />
            <TooltipContent side={isVertical ? 'right' : 'top'} className="text-xs">
              {item.label}
            </TooltipContent>
          </Tooltip>
        );
      })}
    </ToolbarPrimitive>
  );
}
