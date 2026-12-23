import {
  bindDrag,
  bindDragPreview,
  createAutoScroll,
  createChange,
  createTransfer,
  dragThreshold,
  definePrimitive,
  transferMessage,
  type ChangeDetails,
  type DragPreview,
  type TransferDraft,
  type TransferLists,
  type TransferMessage,
  type TransferReason,
} from "@ui-sdk/core";
import { keepFocusInView } from "../../internal/keep-in-view";

/** Which item moved: the lists it left and reached, and its place in the one it reached. */
type SortableListsMove = { key: string; from: string; to: string; index: number };

type SortableListsOptions = {
  /** Every list's item keys in order, by the list's key. Pass it with `onValueChange` to control them. */
  value?: TransferLists;
  defaultValue?: TransferLists;
  onValueChange?: (
    value: TransferLists,
    details: ChangeDetails<TransferReason> & SortableListsMove,
  ) => void;
  /** The lists in the order the keyboard goes through them. Defaults to the order of the value's keys. */
  order?: string[];
  /** Whether a list or a target takes an item. Those that don't are skipped. Defaults to all of them. */
  accepts?: (key: string, list: string) => boolean;
  /**
   * Whether a list keeps its order, like a pool that items are taken from: an
   * item is not moved inside it, and one that comes back takes its old place.
   */
  isListFixed?: (list: string) => boolean;
  /** Runs when a dragged item is let go over a target. The lists don't change by themselves. */
  onTargetDrop?: (drop: { key: string; target: string }) => void;
  /** No item can be picked up. */
  disabled?: boolean;
  /** Whether one item can't be picked up. It still moves aside for others. */
  isItemDisabled?: (key: string) => boolean;
  /** The name screen readers hear for an item. Defaults to its text. */
  itemLabel?: (key: string) => string | undefined;
  /** The name screen readers hear for a list. Defaults to its key. */
  listLabel?: (list: string) => string | undefined;
  /** The text screen readers hear for each step. Defaults to English. */
  message?: (message: TransferMessage) => string;
};

/** The keys that move an item along its list. */
const ALONG = new Set(["ArrowUp", "ArrowDown", "Home", "End"]);

/** Whether the item being moved sits in `list` now, having come from another. */
function isOver(moving: TransferDraft | null, lists: TransferLists, list: string): boolean {
  return moving !== null && moving.from !== list && (lists[list] ?? []).includes(moving.key);
}

const sortableLists = definePrimitive({
  name: "sortable-lists",
  options: {
    value: "value",
    defaultValue: "value",
    onValueChange: "callback",
    onTargetDrop: "callback",
    order: "value",
    accepts: "action",
    isListFixed: "action",
    disabled: "boolean",
    isItemDisabled: "action",
    itemLabel: "action",
    listLabel: "action",
    message: "action",
  },
  controlled: ["value"],
  state: (options: SortableListsOptions) => ({
    value: options.value ?? options.defaultValue ?? {},
    moving: null as TransferDraft | null,
    /** The item a pointer is dragging. */
    dragging: null as string | null,
    /** The target under the dragged item. */
    target: null as string | null,
  }),
  sync: (options) => (options.value === undefined ? {} : { value: options.value }),
  api: (context) => {
    const change = createChange(context);
    const transfer = createTransfer(context, {
      key: "value",
      draft: "moving",
      // A drag ends through `transfer.drop`, which reports a keyboard move: say what it was.
      set: (value, details) =>
        change("value", value, dropped ? { ...details, reason: "drag", event: dropped.event } : details),
      order: () => context.options().order ?? Object.keys(context.store.get().value),
      accepts: (key, list) => context.options().accepts?.(key, list) ?? true,
      disabled: (key) =>
        context.options().disabled === true || context.options().isItemDisabled?.(key) === true,
      label: (key) => context.options().itemLabel?.(key),
      listLabel: (list) => context.options().listLabel?.(list),
      // Putting an item back to drop it on a target is not a cancelled move.
      message: (message) => (silent ? "" : (context.options().message ?? transferMessage)(message)),
    });

    // The drag is followed here, not by `transfer.pointerdown`: that picks the
    // list nearest the pointer by its box, and a list inside another's item
    // is as near as the one around it. Here the innermost one wins.
    const lists = new Map<Element, string>();
    const targets = new Map<Element, string>();
    const items = new Map<string, HTMLElement>();
    let silent = false;
    /** Set while a pointer drag commits, with the event that ended it. */
    let dropped: { event: PointerEvent } | undefined;
    let stop: (() => void) | undefined;
    context.onDestroy(() => stop?.());

    const fixed = (list: string) => context.options().isListFixed?.(list) === true;
    /**
     * Moves the picked-up item in the draft. In a list that keeps its order it
     * stays put, or goes back to the place it has in the value.
     */
    function moveTo(key: string, list: string, index: number) {
      if (!fixed(list)) return transfer.moveTo(list, index);
      if (listOf(key) === list) return false;
      const home = context.store.get().value[list]?.indexOf(key) ?? -1;
      return transfer.moveTo(list, home < 0 ? index : home);
    }
    /** After a key moved the item: back to its own place when it landed in a list that keeps its order. */
    function settle(key: string) {
      const list = listOf(key);
      if (list === undefined || !fixed(list)) return;
      const home = context.store.get().value[list]?.indexOf(key) ?? -1;
      if (home >= 0 && transfer.lists(context.store.get())[list].indexOf(key) !== home) {
        transfer.moveTo(list, home);
      }
    }
    const takes = (key: string, place: string) => context.options().accepts?.(key, place) ?? true;
    const listOf = (key: string) => {
      const shown = transfer.lists(context.store.get());
      return Object.keys(shown).find((list) => shown[list].includes(key));
    };

    /** The target or list the point is in, innermost first, among those that take the item. */
    function placeAt(doc: Document, x: number, y: number, key: string) {
      const own = listOf(key);
      for (let el = doc.elementFromPoint(x, y); el; el = el.parentElement) {
        const target = targets.get(el);
        if (target !== undefined && takes(key, target)) return { target };
        const list = lists.get(el);
        if (list !== undefined && (list === own || takes(key, list))) return { list };
      }
      // Outside every list: the nearest one, so a drag past the edge still sorts.
      let best: { list: string; distance: number } | undefined;
      for (const [el, list] of lists) {
        if (!el.isConnected || (list !== own && !takes(key, list))) continue;
        const rect = el.getBoundingClientRect();
        const dx = x < rect.left ? rect.left - x : x > rect.right ? x - rect.right : 0;
        const dy = y < rect.top ? rect.top - y : y > rect.bottom ? y - rect.bottom : 0;
        const distance = Math.hypot(dx, dy);
        if (!best || distance < best.distance) best = { list, distance };
      }
      return best ? { list: best.list } : undefined;
    }

    function pointerdown(down: PointerEvent, key: string) {
      const start = items.get(key);
      if (!start || down.button !== 0 || context.store.get().moving) return;
      stop?.();
      const doc = start.ownerDocument;
      let preview: DragPreview | undefined;
      let pointer = { x: down.clientX, y: down.clientY };
      let last: PointerEvent | undefined;
      const track = () => {
        if (context.store.get().dragging !== key) return;
        const place = placeAt(doc, pointer.x, pointer.y, key);
        const target = place?.target ?? null;
        if (target !== context.store.get().target) context.store.set({ target });
        if (place?.list === undefined) return;
        const others = (transfer.lists(context.store.get())[place.list] ?? []).filter((other) => other !== key);
        let index = 0;
        for (const other of others) {
          const rect = items.get(other)?.getBoundingClientRect();
          if (rect && rect.top + rect.height / 2 < pointer.y) index++;
        }
        moveTo(key, place.list, index);
      };
      const scroller = createAutoScroll({ onScroll: track, ignore: () => items.get(key) });
      const finish = () => {
        scroller.stop();
        preview?.remove();
        preview = undefined;
        stop = undefined;
        context.store.set({ dragging: null, target: null });
      };
      const unbind = bindDrag(start, down, {
        threshold: dragThreshold,
        cancelOnEscape: true,
        onStart: () => {
          if (!transfer.grab(key)) return false;
          preview = bindDragPreview(start, { x: down.clientX, y: down.clientY });
          preview.el.removeAttribute("data-grabbed");
          context.store.set({ dragging: key, target: null });
          return undefined;
        },
        onMove: ({ x, y, event }) => {
          event.preventDefault();
          last = event;
          pointer = { x, y };
          preview?.move(x, y);
          scroller.update(x, y);
          track();
        },
        onEnd: (event, canceled) => {
          const { dragging, target } = context.store.get();
          finish();
          if (dragging !== key) return;
          if (canceled) {
            transfer.cancel();
          } else if (target !== null) {
            silent = true;
            transfer.cancel();
            silent = false;
            context.options().onTargetDrop?.({ key, target });
          } else {
            dropped = { event: last ?? event };
            try {
              transfer.drop();
            } finally {
              dropped = undefined;
            }
          }
        },
      });
      stop = () => {
        unbind();
        finish();
        transfer.cancel();
      };
    }

    return {
      transfer,
      pointerdown,
      keydown(event: KeyboardEvent, key: string) {
        const grabbed = context.store.get().moving?.key === key;
        const list = listOf(key);
        // In a list that keeps its order the keys along it do nothing.
        if (grabbed && list !== undefined && fixed(list) && ALONG.has(event.key)) {
          event.preventDefault();
          return;
        }
        const handled = transfer.keydown(event, key);
        if (!handled) return;
        // Every key is the move's while an item is up: none reaches a page shortcut. Tab still moves on.
        if (event.key !== "Tab") event.preventDefault();
        if (context.store.get().moving?.key === key) settle(key);
      },
      bindList(el: HTMLElement, list: string) {
        lists.set(el, list);
        const unbind = transfer.bindList(el, list);
        return () => {
          lists.delete(el);
          unbind();
        };
      },
      bindItem(el: HTMLElement, key: string) {
        items.set(key, el);
        const unbind = transfer.bindItem(el, key);
        return () => {
          if (items.get(key) === el) items.delete(key);
          unbind();
        };
      },
      bindTarget(el: Element, target: string) {
        targets.set(el, target);
        return () => {
          targets.delete(el);
        };
      },
    };
  },
  slots: (slot) => ({
    root: slot<object, { lists: TransferLists; moving: string | null }>({
      state: (state, { api }) => ({
        lists: api.transfer.lists(state),
        moving: state.moving?.key ?? null,
      }),
      attrs: (state) => ({ "data-dragging": state.dragging === null ? undefined : "" }),
    }),
    list: slot<{ value: string }, { over: boolean }>({
      props: { value: "string" },
      state: (state, { api, key }) => ({ over: isOver(state.moving, api.transfer.lists(state), key) }),
      attrs: (state, { api, key }) => ({
        "data-over": isOver(state.moving, api.transfer.lists(state), key) ? "" : undefined,
      }),
      bind: (el, { api, key }) => api.bindList(el, key),
    }),
    target: slot<{ value: string }, { over: boolean }>({
      props: { value: "string" },
      state: (state, { key }) => ({ over: state.target === key }),
      attrs: (state, { key }) => ({ "data-over": state.target === key ? "" : undefined }),
      bind: (el, { api, key }) => api.bindTarget(el, key),
    }),
    item: slot<{ value: string }, { grabbed: boolean; dragging: boolean }>({
      props: { value: "string" },
      state: (state, { api, key }) => ({
        grabbed: api.transfer.moving(state, key),
        dragging: state.dragging === key,
      }),
      attrs: (state, { api, key }) => ({
        "data-grabbed": api.transfer.moving(state, key) ? "" : undefined,
        "data-dragging": state.dragging === key ? "" : undefined,
      }),
      bind: (el, { api, key }) => api.bindItem(el, key),
    }),
    handle: slot<{ value?: string }, { grabbed: boolean }>({
      props: { value: { kind: "string", from: "item", required: true } },
      state: (state, { key }) => ({ grabbed: state.moving?.key === key }),
      attrs: (state, { key }) => ({
        type: "button",
        "aria-pressed": String(state.moving?.key === key),
        "data-grabbed": state.moving?.key === key ? "" : undefined,
      }),
      // Space and Enter are handled in keydown, so this only hears a click
      // without a pointer: a screen reader's activation.
      press: ({ api, key, store }, event) => {
        if (event instanceof MouseEvent && event.detail > 0) return;
        if (store.get().dragging) return;
        if (store.get().moving) api.transfer.drop(event);
        else api.transfer.grab(key);
      },
      on: {
        // While a pointer drags, the keys are the drag's: Escape lets go.
        keydown: (event, { api, key, store }) => {
          if (store.get().dragging) return;
          api.keydown(event as KeyboardEvent, key);
          keepFocusInView(event);
        },
        // Firefox clicks a button when Space comes up even though its keydown
        // was handled: without this, Space would pick the item up and drop it.
        keyup: (event) => {
          if ((event as KeyboardEvent).key === " ") event.preventDefault();
        },
        pointerdown: (event, { api, key }) => api.pointerdown(event as PointerEvent, key),
      },
    }),
  }),
  agent: { actions: [] },
});

export { sortableLists, type SortableListsMove, type SortableListsOptions };
