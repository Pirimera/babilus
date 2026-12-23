"use client";

import type { ComponentProps } from "react";
import { createParts } from "@ui-sdk/react/primitive";

import { dragDrop, type DragDropDetails } from "./drag-drop-primitive";

const parts = createParts(dragDrop, { root: "div", item: "div", target: "div" });

export type DragDropProps = ComponentProps<typeof parts.Root>;
export type DragDropItemProps = ComponentProps<typeof parts.Item>;
export type DragDropTargetProps = ComponentProps<typeof parts.Target>;
export type { DragDropDetails };

/**
 * An area where people drag items onto targets with a pointer, like files
 * onto a folder, on UI SDK `bindDrag`. A press that barely moves stays a
 * click, Escape lets go without dropping, and the page scrolls when the
 * pointer nears an edge. It has no keyboard path: offer the same move from a
 * menu or a dialog. `data-dragging` on the root while an item is dragged.
 */
function DragDrop(props: DragDropProps) {
  return <parts.Root {...props} />;
}

/**
 * Something to drag. A copy of it follows the pointer, with
 * `data-drag-preview`, and `data-drag-count` when it stands for several;
 * the item itself has `data-dragging` meanwhile. The copy keeps the item's
 * look as inline styles: a `data-[drag-preview]:` class that changes its box,
 * background or border needs `!` to win.
 */
function DragDropItem(props: DragDropItemProps) {
  return <parts.Item {...props} />;
}

/** Somewhere to drop. `data-over` while the pointer holds an item it takes over it. */
function DragDropTarget(props: DragDropTargetProps) {
  return <parts.Target {...props} />;
}

export { DragDrop, DragDropItem, DragDropTarget };
