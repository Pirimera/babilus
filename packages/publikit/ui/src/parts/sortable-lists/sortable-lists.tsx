"use client";

import { createContext, useCallback, useContext, useId, type ComponentProps } from "react";
import type { TransferLists, TransferMessage } from "@ui-sdk/core";
import { createParts } from "@ui-sdk/react/primitive";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { sortableLists, type SortableListsMove } from "./sortable-lists-primitive";

const parts = createParts(sortableLists, { root: "div", list: "div", target: "div", item: "div", handle: "button" });

const InstructionsIdContext = createContext<string | undefined>(undefined);

function withClassName<State>(
  base: string,
  className: string | ((state: State) => string | undefined) | undefined,
) {
  return typeof className === "function"
    ? (state: State) => cn(base, className(state))
    : cn(base, className);
}

export type SortableListsProps = ComponentProps<typeof parts.Root> & {
  /** Keyboard instructions read with each handle. Defaults to the base label. */
  instructions?: string;
};
export type SortableListsGroupProps = ComponentProps<typeof parts.List>;
export type SortableListsTargetProps = ComponentProps<typeof parts.Target>;
export type SortableListsItemProps = ComponentProps<typeof parts.Item>;
export type SortableListsHandleProps = ComponentProps<typeof parts.Handle>;
export type SortableListsMessage = TransferMessage;
/** Every list's item keys in order, by the list's key. */
export type SortableListsValue = TransferLists;
export type { SortableListsMove };

/**
 * Several lists people reorder and move items between, by dragging a handle
 * or with the keyboard, on UI SDK `createTransfer`. A list can sit inside
 * another's item, like a group's layers under the group, and `accepts` says
 * which lists take an item. Render every list's items from the `lists` its
 * children function gets: they follow the item while it moves.
 */
function SortableLists({ instructions, message, children, ...props }: SortableListsProps) {
  const instructionsId = useId();
  const {
    sortableListsInstructions,
    sortableListsGrabbed,
    sortableListsMoved,
    sortableListsDropped,
    sortableCancelled,
  } = useUiLabels();
  const localizedMessage = useCallback(
    ({ type, label, list, position, total }: TransferMessage) => {
      const place = { label, list, position, total };
      switch (type) {
        case "grab":
          return sortableListsGrabbed(place);
        case "move":
          return sortableListsMoved(place);
        case "drop":
          return sortableListsDropped(place);
        case "cancel":
          return sortableCancelled(label);
        default: {
          const unhandled: never = type;
          return unhandled;
        }
      }
    },
    [sortableListsGrabbed, sortableListsMoved, sortableListsDropped, sortableCancelled],
  );

  return (
    <InstructionsIdContext.Provider value={instructionsId}>
      <parts.Root message={message ?? localizedMessage} {...props}>
        {(state) => (
          <>
            {typeof children === "function" ? children(state) : children}
            <span id={instructionsId} hidden>
              {instructions ?? sortableListsInstructions}
            </span>
          </>
        )}
      </parts.Root>
    </InstructionsIdContext.Provider>
  );
}

/** One list. `data-over` while an item from another list sits in it. */
function SortableListsGroup(props: SortableListsGroupProps) {
  return <parts.List {...props} />;
}

/**
 * Somewhere to drop an item that is not a list on screen, like a collapsed
 * group. `data-over` while a dragged item it takes is over it; letting go
 * there calls `onTargetDrop` and leaves the lists as they were. Pointer only.
 */
function SortableListsTarget(props: SortableListsTargetProps) {
  return <parts.Target {...props} />;
}

/** One item. `data-grabbed` while it is picked up; its dragged copy has `data-drag-preview`. */
function SortableListsItem(props: SortableListsItemProps) {
  return <parts.Item {...props} />;
}

/** The button that picks its item up. Name it with `aria-label`. */
function SortableListsHandle({
  className,
  "aria-describedby": ariaDescribedBy,
  ...props
}: SortableListsHandleProps) {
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

export { SortableLists, SortableListsGroup, SortableListsTarget, SortableListsItem, SortableListsHandle };
