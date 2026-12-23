import {
  createChange,
  createTreeReorder,
  definePrimitive,
  treeReorderMessage,
  type ChangeDetails,
  type TreePlace,
  type TreeReorderDraft,
  type TreeReorderMessage,
  type TreeReorderReason,
  type TreeReorderRow,
} from "@ui-sdk/core";
import { keepFocusInView } from "../../internal/keep-in-view";

/** Which item moved, and where it went: its parent's key (`null` at the top) and its place among that parent's children. */
type SortableTreeMove = { key: string } & TreePlace;

type SortableTreeOptions = {
  /** The rows on screen in reading order, each with its depth from 0. Pass it with `onValueChange` to control them. */
  value?: TreeReorderRow[];
  defaultValue?: TreeReorderRow[];
  onValueChange?: (
    value: TreeReorderRow[],
    details: ChangeDetails<TreeReorderReason> & SortableTreeMove,
  ) => void;
  /** How far a drag goes sideways for one level, in CSS pixels. Defaults to 24. */
  indent?: number;
  /** The deepest an item and the rows under it can go, from 0. Defaults to no limit. */
  maxDepth?: number;
  /** No item can be picked up. */
  disabled?: boolean;
  /** Whether one item can't be picked up. It still moves aside for others. */
  isItemDisabled?: (key: string) => boolean;
  /** The name screen readers hear for an item. Defaults to its text. */
  itemLabel?: (key: string) => string | undefined;
  /** The text screen readers hear for each step. Defaults to English. */
  message?: (message: TreeReorderMessage) => string;
  /** Drags a copy of the row above the page, for a tree that scrolls. Read when the tree mounts. */
  preview?: boolean;
};

const sortableTree = definePrimitive({
  name: "sortable-tree",
  options: {
    value: "value",
    defaultValue: "value",
    onValueChange: "callback",
    indent: "number",
    maxDepth: "number",
    disabled: "boolean",
    isItemDisabled: "action",
    itemLabel: "action",
    message: "action",
    preview: "boolean",
  },
  controlled: ["value"],
  state: (options: SortableTreeOptions) => ({
    value: options.value ?? options.defaultValue ?? [],
    moving: null as TreeReorderDraft | null,
  }),
  sync: (options) => (options.value === undefined ? {} : { value: options.value }),
  api: (context) => {
    const change = createChange(context);
    const tree = createTreeReorder(context, {
      key: "value",
      draft: "moving",
      set: (value, details) => change("value", value, details),
      indent: () => context.options().indent ?? 24,
      maxDepth: () => context.options().maxDepth ?? Number.POSITIVE_INFINITY,
      disabled: (key) =>
        context.options().disabled === true || context.options().isItemDisabled?.(key) === true,
      label: (key) => context.options().itemLabel?.(key),
      message: (message) => (context.options().message ?? treeReorderMessage)(message),
      preview: context.options().preview === true,
    });
    return { tree };
  },
  slots: (slot) => ({
    root: slot<object, { rows: TreeReorderRow[]; moving: string | null }>({
      state: (state, { api }) => ({
        rows: api.tree.rows(state),
        moving: state.moving?.key ?? null,
      }),
    }),
    row: slot<{ value: string }, { grabbed: boolean; dragging: boolean }>({
      props: { value: "string" },
      state: (state, part) => ({
        grabbed: part.api.tree.moving(state, part.key),
        dragging: part.api.tree.dragging(state, part.key),
      }),
      attrs: (state, part) => ({
        "data-grabbed": part.api.tree.moving(state, part.key) ? "" : undefined,
        "data-dragging": part.api.tree.dragging(state, part.key) ? "" : undefined,
      }),
      bind: (el, part) => part.api.tree.bind(el, part.key),
    }),
    handle: slot<{ value?: string }, { grabbed: boolean }>({
      props: { value: { kind: "string", from: "row", required: true } },
      state: (state, part) => ({ grabbed: state.moving?.key === part.key }),
      attrs: (state, part) => ({
        type: "button",
        "aria-pressed": String(state.moving?.key === part.key),
        "data-grabbed": state.moving?.key === part.key ? "" : undefined,
      }),
      // Space and Enter are handled in keydown, so this only hears a click
      // without a pointer: a screen reader's activation.
      press: ({ api, key, store }, event) => {
        if (event instanceof MouseEvent && event.detail > 0) return;
        if (store.get().moving) api.tree.drop(event);
        else api.tree.grab(key);
      },
      on: {
        keydown: (event, { api, key }) => {
          api.tree.keydown(event as KeyboardEvent, key);
          keepFocusInView(event);
        },
        // Firefox clicks a button when Space comes up even though its keydown
        // was handled: without this, Space would pick the item up and drop it.
        keyup: (event) => {
          if ((event as KeyboardEvent).key === " ") event.preventDefault();
        },
        pointerdown: (event, { api, key }) => api.tree.pointerdown(event as PointerEvent, key),
      },
    }),
  }),
  agent: { actions: [] },
});

export { sortableTree, type SortableTreeMove, type SortableTreeOptions };
