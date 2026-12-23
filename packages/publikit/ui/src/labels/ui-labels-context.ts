import { createContext, useContext, useMemo } from 'react';
import type { ImageCropperHandlePosition } from '@ui-sdk/react/image-cropper';
import type { CascaderLabels } from '../components/cascader';
import type { DatePickerLabels } from '../components/date-picker';
import type { ItemActionsLabels } from '../components/item-actions';
import type { LanguageSelectorLabels } from '../components/language-selector';
import type { MultiSelectLabels } from '../components/multi-select';
import type { PullToRefreshIndicatorLabels } from '../components/pull-to-refresh-indicator';
import type { QuickActionsBarLabels } from '../components/quick-actions-bar';
import type { RatingLabels } from '../components/rating';
import type { SearchInputLabels } from '../components/search-input';
import type { TagInputLabels } from '../components/tag-input';
import type { FloatingToolbarLabels } from '../components/floating-toolbar';
import type { TrayBarLabels } from '../components/tray-bar';
import type { TreeSelectLabels } from '../components/tree-select';
import type { TemplateGalleryLabels } from '../components/template-gallery';
import type { ReactionLabels } from '../components/reaction-chips';

/** Accessible labels the UI components show when a caller passes none. */
/** Where a tree item is, for the sortable tree's announcements. `parent` is missing at the top level. */
/** Where an item is among several lists, for the sortable lists' announcements. */
export interface SortableListsPlaceLabel {
  /** What the item is called. */
  label: string;
  /** What the list it is in is called. */
  list: string;
  /** Its place in that list, from 1. */
  position: number;
  /** How many items that list has. */
  total: number;
}

export interface SortableTreePlaceLabel {
  label: string;
  parent: string | undefined;
  /** From 1. */
  level: number;
  /** Among its siblings, from 1. */
  position: number;
  total: number;
}

export interface UiLabels {
  /** Dialog / drawer close button. */
  close: string;
  /** Expandable drawer: grow to full width. */
  expand: string;
  /** Expandable drawer: back to the side panel. */
  collapse: string;
  /** Input clear button (search fields). */
  clear: string;
  /** Password input: show / hide toggle. */
  showPassword: string;
  /** Number input: step up button. */
  increment: string;
  /** Number input: step down button. */
  decrement: string;
  /** Toast region landmark. */
  notifications: string;
  /** Calendar: show the month before. */
  previousMonth: string;
  /** Calendar: show the month after. */
  nextMonth: string;
  /** Date picker popup, single date. */
  chooseDate: string;
  /** Date picker popup, range. */
  chooseDates: string;
  /** Carousel: go back a page. */
  previousSlide: string;
  /** Carousel: go forward a page. */
  nextSlide: string;
  /** Carousel slide name, from 1, e.g. "2 of 5". */
  slidePosition: (position: number, count: number) => string;
  /** Carousel indicator, from 1. */
  goToSlide: (position: number) => string;
  /** Resizable: the handle between two panels. */
  resizePanels: string;
  /** Image cropper: the selection that moves over the image. */
  cropArea: string;
  /** Image cropper: the handle on one edge or corner, by compass point. */
  cropHandle: (position: ImageCropperHandlePosition) => string;
  /** Image cropper: the zoom slider. */
  cropZoom: string;
  /** Image cropper: turn the image a quarter clockwise. */
  cropRotate: string;
  /** Image cropper: mirror the image left to right. */
  cropFlipHorizontal: string;
  /** Image cropper: mirror the image top to bottom. */
  cropFlipVertical: string;
  /** Tree: a branch opened (announced where screen readers don't read it). */
  treeExpanded: string;
  /** Tree: a branch closed. */
  treeCollapsed: string;
  /** Tree: a branch's children started loading. */
  treeLoading: (label: string) => string;
  /** Tree: a branch's children failed to load. */
  treeLoadFailed: (label: string) => string;
  /** Tree: an item's action is still running. */
  treePending: string;
  /** Sortable list: keyboard instructions read with each handle. */
  sortableInstructions: string;
  /** Sortable list: an item was picked up. */
  sortableGrabbed: (label: string, position: number, total: number) => string;
  /** Sortable list: the picked-up item moved one step. */
  sortableMoved: (label: string, position: number, total: number) => string;
  /** Sortable list: the item was dropped. */
  sortableDropped: (label: string, position: number, total: number) => string;
  /** Sortable list: the move was cancelled. */
  sortableCancelled: (label: string) => string;
  /** Sortable lists: keyboard instructions read with each handle. */
  sortableListsInstructions: string;
  /** Sortable lists: an item was picked up. */
  sortableListsGrabbed: (place: SortableListsPlaceLabel) => string;
  /** Sortable lists: the picked-up item moved one step. */
  sortableListsMoved: (place: SortableListsPlaceLabel) => string;
  /** Sortable lists: the item was dropped. The cancelled text is the sortable list's. */
  sortableListsDropped: (place: SortableListsPlaceLabel) => string;
  /** Sortable tree: keyboard instructions read with each handle. */
  sortableTreeInstructions: string;
  /** Sortable tree: an item was picked up. */
  sortableTreeGrabbed: (place: SortableTreePlaceLabel) => string;
  /** Sortable tree: the picked-up item moved one step. */
  sortableTreeMoved: (place: SortableTreePlaceLabel) => string;
  /** Sortable tree: the item was dropped. */
  sortableTreeDropped: (place: SortableTreePlaceLabel) => string;
  /** Sortable tree: the move was cancelled. */
  sortableTreeCancelled: (label: string) => string;
  /** InfoTooltip trigger. */
  moreInformation: string;
  /** StatCard: a rising trend, read after the value, e.g. "Up 12%". */
  statTrendUp: (value: string) => string;
  /** StatCard: a falling trend, e.g. "Down 12%". */
  statTrendDown: (value: string) => string;
  /** NavItem: what a `'dot'` badge means, read after the item name. */
  navBadgeDot: string;
  /** LoadingState spinner (accessible name and visible text). */
  loading: string;
  /** MessageScroller: the button that returns to the newest message. */
  scrollToLatest: string;
  /** AvatarGroup: the "+N" avatar for people past `max`. */
  avatarGroupMore: (count: number) => string;
  /** Pagination landmark and its previous / next links. */
  pagination: {
    navigation: string;
    previous: string;
    next: string;
    goToPrevious: string;
    goToNext: string;
    goToFirst: string;
    goToLast: string;
  };
  /** FileInput: what screen readers hear after a change (`names` is a comma-separated list), and the remove button of one file. */
  fileInput: {
    added: (names: string) => string;
    removed: (names: string) => string;
    rejected: (names: string) => string;
    remove: (name: string) => string;
  };
  /** Breadcrumb landmark. */
  breadcrumb: string;
  /** ColorPickerEyeDropper: picks a color from the screen. */
  eyeDropper: string;

  // Per-component defaults. Each group is that component's own `labels` type, every
  // key filled; a component's `labels` prop still overrides key by key.
  multiSelect: Required<MultiSelectLabels>;
  treeSelect: Required<TreeSelectLabels>;
  cascader: Required<CascaderLabels>;
  datePicker: Required<DatePickerLabels>;
  languageSelector: Required<LanguageSelectorLabels>;
  searchInput: Required<Pick<SearchInputLabels, 'placeholder'>>;
  tagInput: Required<TagInputLabels>;
  pullToRefresh: Required<PullToRefreshIndicatorLabels>;
  rating: Required<RatingLabels>;
  floatingToolbar: Required<FloatingToolbarLabels>;
  quickActionsBar: Required<QuickActionsBarLabels>;
  itemActions: Required<ItemActionsLabels>;
  trayBar: Required<TrayBarLabels>;
  templateGallery: Required<Pick<TemplateGalleryLabels, 'apply' | 'cancel'>>;
  reactions: Required<ReactionLabels>;
}

/** What a host passes: any flat key, and any group partially. */
export type UiLabelsInput = {
  [K in keyof UiLabels]?: UiLabels[K] extends string | ((...args: never[]) => string)
    ? UiLabels[K]
    : Partial<UiLabels[K]>;
};

function treePlace({ parent, level, position, total }: SortableTreePlaceLabel): string {
  return `Level ${level}${parent ? ` in ${parent}` : ''}, position ${position} of ${total}`;
}

const CROP_HANDLE_NAMES: Record<ImageCropperHandlePosition, string> = {
  n: 'Top edge',
  e: 'Right edge',
  s: 'Bottom edge',
  w: 'Left edge',
  ne: 'Top right corner',
  nw: 'Top left corner',
  se: 'Bottom right corner',
  sw: 'Bottom left corner',
};

export const DEFAULT_UI_LABELS: UiLabels = {
  close: 'Close',
  expand: 'Expand',
  collapse: 'Collapse',
  clear: 'Clear',
  showPassword: 'Show password',
  increment: 'Increase',
  decrement: 'Decrease',
  notifications: 'Notifications',
  previousMonth: 'Previous month',
  nextMonth: 'Next month',
  chooseDate: 'Choose date',
  chooseDates: 'Choose dates',
  previousSlide: 'Previous slide',
  nextSlide: 'Next slide',
  slidePosition: (position, count) => `${position} of ${count}`,
  goToSlide: (position) => `Go to slide ${position}`,
  resizePanels: 'Resize panels',
  cropArea: 'Crop area',
  cropHandle: (position) => CROP_HANDLE_NAMES[position],
  cropZoom: 'Zoom',
  cropRotate: 'Rotate',
  cropFlipHorizontal: 'Flip horizontally',
  cropFlipVertical: 'Flip vertically',
  treeExpanded: 'Expanded',
  treeCollapsed: 'Collapsed',
  treeLoading: (label) => `Loading ${label}`,
  treeLoadFailed: (label) => `Couldn't load ${label}.`,
  treePending: 'Loading',
  sortableInstructions:
    'Press Space or Enter to pick up, the arrow keys to move, Space or Enter to drop, Escape to cancel.',
  sortableGrabbed: (label, position, total) => `Picked up ${label}. Position ${position} of ${total}.`,
  sortableMoved: (label, position, total) => `${label} moved to position ${position} of ${total}.`,
  sortableDropped: (label, position, total) => `Dropped ${label} at position ${position} of ${total}.`,
  sortableCancelled: (label) => `Moving ${label} was cancelled.`,
  sortableListsInstructions:
    'Press Space or Enter to pick up, Up and Down to move, Left and Right to change the list, Space or Enter to drop, Escape to cancel.',
  sortableListsGrabbed: ({ label, list, position, total }) =>
    `Picked up ${label}. ${list}, position ${position} of ${total}.`,
  sortableListsMoved: ({ label, list, position, total }) =>
    `${label}: ${list}, position ${position} of ${total}.`,
  sortableListsDropped: ({ label, list, position, total }) =>
    `Dropped ${label}. ${list}, position ${position} of ${total}.`,
  sortableTreeInstructions:
    'Press Space or Enter to pick up, Up and Down to move, Left and Right to change the level, Space or Enter to drop, Escape to cancel.',
  sortableTreeGrabbed: (place) => `Picked up ${place.label}. ${treePlace(place)}.`,
  sortableTreeMoved: (place) => `${place.label}: ${treePlace(place).toLowerCase()}.`,
  sortableTreeDropped: (place) => `Dropped ${place.label}. ${treePlace(place)}.`,
  sortableTreeCancelled: (label) => `Moving ${label} was cancelled.`,
  moreInformation: 'More information',
  statTrendUp: (value) => `Up ${value}`,
  statTrendDown: (value) => `Down ${value}`,
  navBadgeDot: 'New activity',
  loading: 'Loading…',
  scrollToLatest: 'Jump to latest',
  avatarGroupMore: (count) => (count === 1 ? '1 more person' : `${count} more people`),
  pagination: {
    navigation: 'Pagination',
    previous: 'Previous',
    next: 'Next',
    goToPrevious: 'Go to previous page',
    goToNext: 'Go to next page',
    goToFirst: 'Go to first page',
    goToLast: 'Go to last page',
  },
  fileInput: {
    added: (names) => `Added ${names}.`,
    removed: (names) => `Removed ${names}.`,
    rejected: (names) => `Not added: ${names}.`,
    remove: (name) => `Remove ${name}`,
  },
  breadcrumb: 'Breadcrumb',
  eyeDropper: 'Pick a color from the screen',
  multiSelect: {
    placeholder: 'Select items',
    selectedCount: '{count} selected',
    clear: 'Clear all',
    removeOption: 'Remove',
    empty: 'No results',
    toggle: 'Show options',
  },
  treeSelect: { placeholder: 'Select…', selectedCount: '{count} selected' },
  cascader: { placeholder: 'Select…' },
  datePicker: { placeholder: 'Pick a date', previous: 'Previous', next: 'Next', today: 'Today' },
  languageSelector: {
    placeholder: 'Select language',
    searchPlaceholder: 'Search language…',
    empty: 'No language found.',
  },
  searchInput: { placeholder: 'Search…' },
  tagInput: { placeholder: 'Type and press Enter', removeTag: 'Remove {tag}' },
  pullToRefresh: { pulling: 'Pull to refresh', ready: 'Release to refresh', refreshing: 'Refreshing' },
  rating: { item: 'Rate {value} out of {max}' },
  floatingToolbar: { toolbar: 'Toolbar', move: 'Drag to move' },
  quickActionsBar: { label: 'Quick actions' },
  itemActions: { toolbar: 'Actions', more: 'More actions' },
  trayBar: {
    unpinAll: 'Unpin all',
    open: 'Open',
    removeFromTray: 'Remove from tray',
    collapseTray: 'Collapse tray',
    expandTray: 'Expand tray',
    busy: 'Busy',
  },
  templateGallery: { apply: 'Apply', cancel: 'Cancel' },
  reactions: {
    add: 'Add reaction',
    names: {
      thumbsUp: 'Thumbs up',
      heart: 'Heart',
      smile: 'Smile',
      celebrate: 'Celebrate',
      thinking: 'Thinking',
      eyes: 'Eyes',
      fire: 'Fire',
      check: 'Check',
    },
  },
};

/** Fills `input` over the defaults: flat keys replace, groups merge key by key. */
export function resolveUiLabels(input: UiLabelsInput): UiLabels {
  const resolved: Record<string, unknown> = { ...DEFAULT_UI_LABELS };
  for (const [key, value] of Object.entries(input)) {
    if (value === undefined) continue;
    const fallback = resolved[key];
    resolved[key] =
      typeof fallback === 'object' && fallback !== null && typeof value === 'object'
        ? { ...fallback, ...Object.fromEntries(Object.entries(value).filter(([, v]) => v !== undefined)) }
        : value;
  }
  return resolved as unknown as UiLabels;
}

export const UiLabelsContext = createContext<UiLabels>(DEFAULT_UI_LABELS);

export function useUiLabels(): UiLabels {
  return useContext(UiLabelsContext);
}

type LabelGroup = {
  [K in keyof UiLabels]: UiLabels[K] extends string | ((...args: never[]) => string) ? never : K;
}[keyof UiLabels];

/** One component's labels: the host's group from `UiLabelsProvider`, overridden key by key by `overrides`. */
export function useComponentLabels<K extends LabelGroup>(
  group: K,
  overrides?: Partial<UiLabels[K]>,
): UiLabels[K] {
  const defaults = useUiLabels()[group];
  return useMemo(() => {
    if (!overrides) return defaults;
    const defined = Object.fromEntries(Object.entries(overrides).filter(([, value]) => value !== undefined));
    return { ...defaults, ...defined } as UiLabels[K];
  }, [defaults, overrides]);
}
