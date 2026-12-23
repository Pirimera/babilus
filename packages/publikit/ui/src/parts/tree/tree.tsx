import { useCallback, type ComponentProps } from "react";
import {
  Tree as TreePrimitive,
  TreeItem as TreeItemPrimitive,
  TreeItemCheckbox as TreeItemCheckboxPrimitive,
  TreeItemIndicator as TreeItemIndicatorPrimitive,
  TreeItemLabel as TreeItemLabelPrimitive,
  type TreeAnnouncement,
  type TreeMode,
  type TreeProps,
} from "@ui-sdk/react/tree";
import { Check, ChevronRight, Minus } from "lucide-react";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { checkboxBoxClassName } from "../../internal/checkbox-class-names";

type ClassName = string | undefined;
export type TreeItemProps = ComponentProps<typeof TreeItemPrimitive> & { className?: ClassName };
export type TreeItemLabelProps = ComponentProps<typeof TreeItemLabelPrimitive> & { className?: ClassName };
export type TreeItemIndicatorProps = ComponentProps<typeof TreeItemIndicatorPrimitive> & { className?: ClassName };
export type TreeItemCheckboxProps = ComponentProps<typeof TreeItemCheckboxPrimitive> & { className?: ClassName };

/** UI SDK Tree whose screen reader announcements come from the base labels. */
function Tree<Mode extends TreeMode = "single">({
  announcement,
  pendingAnnouncement,
  ...props
}: TreeProps<Mode>) {
  const { treeExpanded, treeCollapsed, treeLoading, treeLoadFailed, treePending } = useUiLabels();
  const localizedAnnouncement = useCallback(
    ({ type, label }: TreeAnnouncement) => {
      switch (type) {
        case "expanded":
          return treeExpanded;
        case "collapsed":
          return treeCollapsed;
        case "loading":
          return treeLoading(label);
        case "load-failed":
          return treeLoadFailed(label);
        default: {
          const unhandled: never = type;
          return unhandled;
        }
      }
    },
    [treeExpanded, treeCollapsed, treeLoading, treeLoadFailed],
  );
  return (
    <TreePrimitive<Mode>
      announcement={announcement ?? localizedAnnouncement}
      pendingAnnouncement={pendingAnnouncement ?? treePending}
      {...props}
    />
  );
}

function TreeItem({ className, ...props }: TreeItemProps) {
  return <TreeItemPrimitive className={cn("group/tree-item outline-none", className)} {...props} />;
}

/** One row: indented by its level, highlighted on focus and when selected. */
function TreeItemLabel({ className, ...props }: TreeItemLabelProps) {
  return (
    <TreeItemLabelPrimitive
      className={cn(
        "group/tree-item-label flex cursor-default items-center gap-2 rounded-md py-1.5 pe-2 text-sm transition-colors",
        "ps-[calc(0.5rem+(var(--tree-level)-1)*1rem)] hover:bg-accent",
        "in-[[data-slot=tree-item]:focus-visible]:bg-accent in-[[data-slot=tree-item]:focus-visible]:ring-2 in-[[data-slot=tree-item]:focus-visible]:ring-ring",
        "data-[selected]:bg-accent data-[selected]:text-accent-foreground",
        "data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

/** Branch chevron; turns when the branch opens and points the reading way in RTL. */
function TreeItemIndicator({ className, children, ...props }: TreeItemIndicatorProps) {
  return (
    <TreeItemIndicatorPrimitive className={cn("flex size-4 shrink-0 text-muted-foreground", className)} {...props}>
      {children ?? (
        <ChevronRight
          aria-hidden="true"
          className="size-4 transition-transform rtl:rotate-180 group-data-[expanded]/tree-item-label:rotate-90 motion-reduce:transition-none"
        />
      )}
    </TreeItemIndicatorPrimitive>
  );
}

/** Checkbox of a row in a `multiple` tree; shows a dash when only some children are checked. */
function TreeItemCheckbox({ className, children, ...props }: TreeItemCheckboxProps) {
  return (
    <TreeItemCheckboxPrimitive
      className={cn(checkboxBoxClassName, "group/tree-item-checkbox flex items-center justify-center", className)}
      {...props}
    >
      {children ?? (
        <>
          <Check aria-hidden="true" className="hidden size-3.5 group-data-[checked]/tree-item-checkbox:block" />
          <Minus aria-hidden="true" className="hidden size-3.5 group-data-[indeterminate]/tree-item-checkbox:block" />
        </>
      )}
    </TreeItemCheckboxPrimitive>
  );
}

export { Tree, TreeItem, TreeItemCheckbox, TreeItemIndicator, TreeItemLabel };
export { TreeGroup } from "@ui-sdk/react/tree";
export type {
  TreeActionDetails,
  TreeAnnouncement,
  TreeExpandedChangeReason,
  TreeItemData,
  TreeItemState,
  TreeMode,
  TreeProps,
  TreeValue,
} from "@ui-sdk/react/tree";
