import {
  createChange,
  createReorder,
  definePrimitive,
  reorderMessage,
  type ChangeDetails,
  type ReorderDraft,
  type ReorderMessage,
  type ReorderOrientation,
  type ReorderReason,
} from "@ui-sdk/core";
import { keepFocusInView } from "../../internal/keep-in-view";

type SortableListOptions = {
  /** The item keys in order. Pass it with `onValueChange` to control the order. */
  value?: string[];
  defaultValue?: string[];
  onValueChange?: (value: string[], details: ChangeDetails<ReorderReason>) => void;
  /** How the items run. Defaults to `vertical`. */
  orientation?: ReorderOrientation;
  /** No item can be picked up. */
  disabled?: boolean;
  /** The name screen readers hear for an item. Defaults to its text. */
  itemLabel?: (key: string) => string | undefined;
  /** The text screen readers hear for each step. Defaults to English. */
  message?: (message: ReorderMessage) => string;
};

const sortableList = definePrimitive({
  name: "sortable-list",
  options: {
    value: "value",
    defaultValue: "value",
    onValueChange: "callback",
    orientation: "string",
    disabled: "boolean",
    itemLabel: "action",
    message: "action",
  },
  controlled: ["value"],
  state: (options: SortableListOptions) => ({
    value: options.value ?? options.defaultValue ?? [],
    moving: null as ReorderDraft | null,
  }),
  sync: (options) => (options.value === undefined ? {} : { value: options.value }),
  api: (context) => {
    const change = createChange(context);
    const reorder = createReorder(context, {
      slot: "item",
      key: "value",
      draft: "moving",
      set: (value, details) => change("value", value, details),
      orientation: () => context.options().orientation ?? "vertical",
      disabled: () => context.options().disabled === true,
      label: (key) => context.options().itemLabel?.(key),
      message: (message) => (context.options().message ?? reorderMessage)(message),
    });
    return { reorder };
  },
  slots: (slot) => ({
    root: slot<object, { order: string[]; moving: string | null }>({
      role: "list",
      state: (state, { api }) => ({
        order: api.reorder.order(state),
        moving: state.moving?.key ?? null,
      }),
    }),
    item: slot<{ value: string }, { grabbed: boolean; dragging: boolean }>({
      role: "listitem",
      props: { value: "string" },
      state: (state, part) => ({
        grabbed: part.api.reorder.moving(state, part.key),
        dragging: part.api.reorder.dragging(state, part.key),
      }),
      attrs: (state, part) => ({
        "data-grabbed": part.api.reorder.moving(state, part.key) ? "" : undefined,
        "data-dragging": part.api.reorder.dragging(state, part.key) ? "" : undefined,
      }),
      bind: (el, part) => part.api.reorder.bind(el, part),
    }),
    handle: slot<{ value?: string }, { grabbed: boolean }>({
      props: { value: { kind: "string", from: "item", required: true } },
      state: (state, part) => ({ grabbed: part.api.reorder.moving(state, part.key) }),
      attrs: (state, part) => ({
        type: "button",
        "aria-pressed": String(part.api.reorder.moving(state, part.key)),
        "data-grabbed": part.api.reorder.moving(state, part.key) ? "" : undefined,
      }),
      // Space and Enter are handled in keydown, so this only hears a click
      // without a pointer: a screen reader's activation.
      press: ({ api, key, store }, event) => {
        if (event instanceof MouseEvent && event.detail > 0) return;
        if (store.get().moving) api.reorder.drop(event);
        else api.reorder.grab(key);
      },
      on: {
        keydown: (event, { api, key }) => {
          api.reorder.keydown(event as KeyboardEvent, key);
          keepFocusInView(event);
        },
        // Firefox clicks a button when Space comes up even though its keydown
        // was handled: without this, Space would pick the item up and drop it.
        keyup: (event) => {
          if ((event as KeyboardEvent).key === " ") event.preventDefault();
        },
        pointerdown: (event, { api, key }) => api.reorder.pointerdown(event as PointerEvent, key),
      },
    }),
  }),
  agent: { actions: [] },
});

export { sortableList, type SortableListOptions };
