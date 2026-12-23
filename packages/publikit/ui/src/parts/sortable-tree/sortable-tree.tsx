"use client";

import { createContext, useCallback, useContext, useId, useSyncExternalStore, type ComponentProps } from "react";
import { createPortal } from "react-dom";
import type { TreeReorderMessage, TreeReorderRow } from "@ui-sdk/core";
import { createParts } from "@ui-sdk/react/primitive";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { sortableTree, type SortableTreeMove } from "./sortable-tree-primitive";

const parts = createParts(sortableTree, { root: "div", row: "div", handle: "button" });

const InstructionsIdContext = createContext<string | undefined>(undefined);

function withClassName<State>(
  base: string,
  className: string | ((state: State) => string | undefined) | undefined,
) {
  return typeof className === "function"
    ? (state: State) => cn(base, className(state))
    : cn(base, className);
}

const subscribeNever = () => () => undefined;
const onClient = () => true;
const onServer = () => false;

export type SortableTreeProps = ComponentProps<typeof parts.Root> & {
  /** Keyboard instructions read with each handle. Defaults to the base label. */
  instructions?: string;
};
export type SortableTreeRowProps = ComponentProps<typeof parts.Row>;
export type SortableTreeHandleProps = ComponentProps<typeof parts.Handle>;
export type SortableTreeMessage = TreeReorderMessage;
/** One row of the tree in reading order: its key and how deep it is, from 0. */
export type SortableTreeRowData = TreeReorderRow;
export type { SortableTreeMove };

/**
 * A tree people reorder and nest by dragging a handle or with the keyboard,
 * on UI SDK `createTreeReorder`. It takes the rows on screen flat, each with
 * its depth; an item moves with everything under it. Render the rows its
 * children function gets, indented by their depth: they follow the item while
 * it moves. It sets no role, so the rows can be a table's (`render`).
 */
function SortableTree({ instructions, message, ...props }: SortableTreeProps) {
  const instructionsId = useId();
  const mounted = useSyncExternalStore(subscribeNever, onClient, onServer);
  const {
    sortableTreeInstructions,
    sortableTreeGrabbed,
    sortableTreeMoved,
    sortableTreeDropped,
    sortableTreeCancelled,
  } = useUiLabels();
  const localizedMessage = useCallback(
    ({ type, label, parent, level, position, total }: TreeReorderMessage) => {
      const place = { label, parent, level, position, total };
      switch (type) {
        case "grab":
          return sortableTreeGrabbed(place);
        case "move":
          return sortableTreeMoved(place);
        case "drop":
          return sortableTreeDropped(place);
        case "cancel":
          return sortableTreeCancelled(label);
        default: {
          const unhandled: never = type;
          return unhandled;
        }
      }
    },
    [sortableTreeGrabbed, sortableTreeMoved, sortableTreeDropped, sortableTreeCancelled],
  );

  return (
    <InstructionsIdContext.Provider value={instructionsId}>
      <parts.Root message={message ?? localizedMessage} {...props} />
      {/* On the body: the tree can be a table's body, where no sibling is valid. */}
      {mounted
        ? createPortal(
            <span id={instructionsId} hidden>
              {instructions ?? sortableTreeInstructions}
            </span>,
            document.body,
          )
        : null}
    </InstructionsIdContext.Provider>
  );
}

/** One row. `data-grabbed` while it is picked up, by itself or under the item that is. */
function SortableTreeRow(props: SortableTreeRowProps) {
  return <parts.Row {...props} />;
}

/** The button that picks its row up. Name it with `aria-label`. */
function SortableTreeHandle({
  className,
  "aria-describedby": ariaDescribedBy,
  ...props
}: SortableTreeHandleProps) {
  const instructionsId = useContext(InstructionsIdContext);
  return (
    <parts.Handle
      aria-describedby={ariaDescribedBy ?? instructionsId}
      className={withClassName(
        "cursor-grab touch-none select-none data-[grabbed]:cursor-grabbing",
        className,
      )}
      {...props}
    />
  );
}

export { SortableTree, SortableTreeRow, SortableTreeHandle };
