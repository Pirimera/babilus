import {
  bindDrag,
  bindDragPreview,
  createAutoScroll,
  definePrimitive,
  dragThreshold,
  type DragPreview,
} from "@ui-sdk/core";

/** What was dropped, and the target it was dropped on. */
type DragDropDetails = { item: string; target: string };

type DragDropOptions = {
  /** Runs when an item is let go over a target that takes it. */
  onDrop?: (drop: DragDropDetails) => void;
  /** Whether a target takes an item. Defaults to every target. */
  canDrop?: (item: string, target: string) => boolean;
  /** How many things an item stands for, like the selection it is part of. Above 1 it shows on the copy as `data-drag-count`. */
  itemCount?: (item: string) => number;
  /** No item can be dragged. */
  disabled?: boolean;
};

type DragDropState = {
  /** The item a pointer is dragging. */
  dragging: string | null;
  /** The target under the pointer, when it takes the item. */
  over: string | null;
};

const dragDrop = definePrimitive({
  name: "drag-drop",
  options: {
    onDrop: "callback",
    canDrop: "action",
    itemCount: "action",
    disabled: "boolean",
  },
  state: (_options: DragDropOptions): DragDropState => ({ dragging: null, over: null }),
  api: (context) => {
    const targets = new Map<Element, string>();
    let stop: (() => void) | undefined;

    const targetAt = (doc: Document, x: number, y: number, item: string): string | null => {
      const canDrop = context.options().canDrop;
      // The innermost target that takes the item: a row inside a droppable pane wins over the pane.
      for (let el = doc.elementFromPoint(x, y); el; el = el.parentElement) {
        const target = targets.get(el);
        if (target !== undefined && (canDrop?.(item, target) ?? true)) return target;
      }
      return null;
    };

    context.onDestroy(() => stop?.());

    return {
      bindTarget(el: Element, key: string) {
        targets.set(el, key);
        return () => {
          if (targets.get(el) === key) targets.delete(el);
        };
      },
      pointerdown(down: PointerEvent, key: string, el: HTMLElement) {
        if (down.button !== 0 || context.options().disabled === true) return;
        stop?.();
        const doc = el.ownerDocument;
        let preview: DragPreview | undefined;
        let last: { x: number; y: number } | undefined;
        const over = () => {
          if (!last) return;
          const target = targetAt(doc, last.x, last.y, key);
          if (target !== context.store.get().over) context.store.set({ over: target });
        };
        const scroll = createAutoScroll({ onScroll: over, ignore: () => preview?.el });
        const finish = () => {
          scroll.stop();
          preview?.remove();
          preview = undefined;
          stop = undefined;
          context.store.set({ dragging: null, over: null });
        };
        const unbind = bindDrag(el, down, {
          threshold: dragThreshold,
          cancelOnEscape: true,
          onStart: () => {
            if (context.options().disabled === true) return false;
            preview = bindDragPreview(el, { x: down.clientX, y: down.clientY });
            const count = context.options().itemCount?.(key) ?? 1;
            if (count > 1) preview.el.setAttribute("data-drag-count", String(count));
            context.store.set({ dragging: key, over: null });
            return undefined;
          },
          onMove: ({ x, y }) => {
            last = { x, y };
            preview?.move(x, y);
            scroll.update(x, y);
            over();
          },
          onEnd: (_event, canceled) => {
            const target = context.store.get().over;
            const started = context.store.get().dragging === key;
            finish();
            if (started && !canceled && target !== null) {
              context.options().onDrop?.({ item: key, target });
            }
          },
        });
        stop = () => {
          unbind();
          finish();
        };
      },
    };
  },
  slots: (slot) => ({
    root: slot<object, DragDropState>({
      state: (state) => ({ dragging: state.dragging, over: state.over }),
      attrs: (state) => ({ "data-dragging": state.dragging === null ? undefined : "" }),
    }),
    item: slot<{ value: string }, { dragging: boolean }>({
      props: { value: "string" },
      state: (state, { key }) => ({ dragging: state.dragging === key }),
      attrs: (state, { key }) => ({ "data-dragging": state.dragging === key ? "" : undefined }),
      on: {
        pointerdown: (event, { api, key, el }) => {
          if (el) api.pointerdown(event as PointerEvent, key, el);
        },
      },
    }),
    target: slot<{ value: string }, { over: boolean }>({
      props: { value: "string" },
      state: (state, { key }) => ({ over: state.over === key }),
      attrs: (state, { key }) => ({ "data-over": state.over === key ? "" : undefined }),
      bind: (el, { api, key }) => api.bindTarget(el, key),
    }),
  }),
  agent: { actions: [] },
});

export { dragDrop, type DragDropDetails, type DragDropOptions };
