"use client";

import { createContext, useCallback, useContext, useId, type ComponentProps } from "react";
import type { ReorderMessage } from "@ui-sdk/core";
import { createParts } from "@ui-sdk/react/primitive";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { sortableList } from "./sortable-list-primitive";

const parts = createParts(sortableList, { root: "ul", item: "li", handle: "button" });

const InstructionsIdContext = createContext<string | undefined>(undefined);

function withClassName<State>(
  base: string,
  className: string | ((state: State) => string | undefined) | undefined,
) {
  return typeof className === "function"
    ? (state: State) => cn(base, className(state))
    : cn(base, className);
}

export type SortableListProps = ComponentProps<typeof parts.Root> & {
  /** Keyboard instructions read with each handle. Defaults to the base label. */
  instructions?: string;
};
export type SortableListItemProps = ComponentProps<typeof parts.Item>;
export type SortableListHandleProps = ComponentProps<typeof parts.Handle>;
export type SortableListMessage = ReorderMessage;

/**
 * A list people reorder by dragging a handle or with the keyboard, on UI SDK
 * `createReorder`. Render the items in the order its children function gets:
 * it follows the item while it moves.
 */
function SortableList({ instructions, message, className, ...props }: SortableListProps) {
  const instructionsId = useId();
  const { sortableInstructions, sortableGrabbed, sortableMoved, sortableDropped, sortableCancelled } =
    useUiLabels();
  const localizedMessage = useCallback(
    ({ type, label, position, total }: ReorderMessage) => {
      switch (type) {
        case "grab":
          return sortableGrabbed(label, position, total);
        case "move":
          return sortableMoved(label, position, total);
        case "drop":
          return sortableDropped(label, position, total);
        case "cancel":
          return sortableCancelled(label);
        default: {
          const unhandled: never = type;
          return unhandled;
        }
      }
    },
    [sortableGrabbed, sortableMoved, sortableDropped, sortableCancelled],
  );

  return (
    <InstructionsIdContext.Provider value={instructionsId}>
      <parts.Root
        message={message ?? localizedMessage}
        className={withClassName("m-0 list-none p-0", className)}
        {...props}
      />
      <span id={instructionsId} hidden>
        {instructions ?? sortableInstructions}
      </span>
    </InstructionsIdContext.Provider>
  );
}

function SortableListItem({ className, ...props }: SortableListItemProps) {
  return (
    <parts.Item
      className={withClassName(
        "data-[dragging]:relative data-[dragging]:z-10 data-[dragging]:translate-x-(--drag-x) data-[dragging]:translate-y-(--drag-y)",
        className,
      )}
      {...props}
    />
  );
}

/** The button that picks its item up. Name it with `aria-label`. */
function SortableListHandle({
  className,
  "aria-describedby": ariaDescribedBy,
  ...props
}: SortableListHandleProps) {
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

export { SortableList, SortableListItem, SortableListHandle };
