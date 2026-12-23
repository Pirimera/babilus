import { useState } from 'react';
import {
  Tree,
  TreeGroup,
  TreeItem,
  TreeItemCheckbox,
  TreeItemIndicator,
  TreeItemLabel,
} from '../../parts/tree';
import { Check, ChevronDown, ChevronRight } from 'lucide-react';
import { cn } from '@publikit/utils';
import { Button } from '../../parts/button';
import { checkboxBoxClassName } from '../../internal/checkbox-class-names';
import { Popover, PopoverContent, PopoverTrigger } from '../../parts/popover';
import { useComponentLabels } from '../../labels/ui-labels-context';
import { ScrollArea } from '../../parts/scroll-area';

export interface TreeSelectOption {
  value: string;
  label: string;
  children?: TreeSelectOption[];
}

/** Trigger shape. `pill` is a compact rounded-full trigger for filter bars. */
export type TreeSelectVariant = 'default' | 'pill';

export interface TreeSelectLabels {
  placeholder?: string;
  /** Trigger text in multiple mode. `{count}` is replaced. Default: `{count} selected`. */
  selectedCount?: string;
}

export interface TreeSelectClassNames {
  trigger?: string;
  popover?: string;
  options?: string;
  option?: string;
  optionSelected?: string;
}

interface TreeSelectBaseProps {
  options: TreeSelectOption[];
  variant?: TreeSelectVariant;
  disabled?: boolean;
  className?: string;
  classNames?: TreeSelectClassNames;
  labels?: TreeSelectLabels;
}

export interface TreeSelectSingleProps extends TreeSelectBaseProps {
  selectionMode?: 'single';
  value?: string;
  onValueChange: (value: string | undefined) => void;
}

export interface TreeSelectMultipleProps extends TreeSelectBaseProps {
  selectionMode: 'multiple';
  value: string[];
  onValueChange: (value: string[]) => void;
}

export type TreeSelectProps = TreeSelectSingleProps | TreeSelectMultipleProps;


const VARIANT_TRIGGER_CLASS_NAMES: Record<TreeSelectVariant, string> = {
  default: 'w-48 justify-between font-normal',
  pill:
    'h-8 w-36 justify-between rounded-full text-sm font-normal focus:ring-0 focus:ring-offset-0 focus:border-primary',
};

function findLabel(nodes: TreeSelectOption[], target: string): string | undefined {
  for (const node of nodes) {
    if (node.value === target) return node.label;
    if (node.children) {
      const found = findLabel(node.children, target);
      if (found) return found;
    }
  }
  return undefined;
}

function getTriggerLabel(props: TreeSelectProps, labels: Required<TreeSelectLabels>): string {
  const placeholder = labels.placeholder;
  if (props.selectionMode === 'multiple') {
    if (props.value.length === 0) return placeholder;
    const template = labels.selectedCount;
    return template.replace('{count}', String(props.value.length));
  }
  return props.value ? (findLabel(props.options, props.value) ?? placeholder) : placeholder;
}

/** Popover tree picker: single mode selects one item, multiple mode checks items independently. */
export function TreeSelect(props: TreeSelectProps) {
  const { options, variant = 'default', disabled, className, classNames } = props;
  const [open, setOpen] = useState(false);
  const multiple = props.selectionMode === 'multiple';
  const labels = useComponentLabels('treeSelect', props.labels);
  const triggerLabel = getTriggerLabel(props, labels);
  const treeLabel = labels.placeholder;

  const isSelected = (value: string): boolean =>
    props.selectionMode === 'multiple' ? props.value.includes(value) : props.value === value;

  const renderItems = (nodes: TreeSelectOption[]) =>
    nodes.map((node) => {
      const hasChildren = (node.children?.length ?? 0) > 0;
      return (
        <TreeItem key={node.value} value={node.value} className="outline-none">
          <TreeItemLabel
            className={cn(
              'group/tree-select-option flex cursor-pointer items-center gap-2 rounded-md py-1.5 pe-2 text-sm transition-colors',
              'ps-[calc(0.5rem+(var(--tree-level)-1)*1rem)] hover:bg-accent',
              'in-[[data-slot=tree-item]:focus-visible]:bg-accent data-[selected]:bg-accent',
              'data-[disabled]:pointer-events-none data-[disabled]:opacity-50',
              classNames?.option,
              isSelected(node.value) && classNames?.optionSelected,
            )}
          >
            <span className="flex w-4 items-center justify-center">
              {hasChildren && (
                <TreeItemIndicator className="flex text-muted-foreground">
                  <ChevronRight
                    className="h-4 w-4 transition-transform group-data-[expanded]/tree-select-option:rotate-90 rtl:rotate-180 rtl:group-data-[expanded]/tree-select-option:rotate-90"
                    aria-hidden
                  />
                </TreeItemIndicator>
              )}
            </span>
            {multiple && (
              <TreeItemCheckbox
                className={cn(checkboxBoxClassName, 'group/tree-select-check flex items-center justify-center')}
              >
                <Check
                  className="hidden h-3.5 w-3.5 group-data-[checked]/tree-select-check:block"
                  aria-hidden
                />
              </TreeItemCheckbox>
            )}
            <span className="flex-1">{node.label}</span>
            {!multiple && (
              <Check
                className="hidden h-4 w-4 text-primary group-data-[selected]/tree-select-option:block"
                aria-hidden
              />
            )}
          </TreeItemLabel>
          {hasChildren && <TreeGroup>{renderItems(node.children ?? [])}</TreeGroup>}
        </TreeItem>
      );
    });

  const treeClassName = 'outline-none';

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          <Button
            type="button"
            variant="outline"
            disabled={disabled}
            className={cn(VARIANT_TRIGGER_CLASS_NAMES[variant], classNames?.trigger, className)}
          >
            <span className="truncate">{triggerLabel}</span>
            <ChevronDown className="ms-2 h-4 w-4 shrink-0 opacity-50" aria-hidden />
          </Button>
        }
      />
      <PopoverContent
        className={cn('w-(--anchor-width) min-w-48 p-0', classNames?.popover)}
        align="start"
      >
        <ScrollArea viewportClassName={cn('max-h-[300px] p-1', classNames?.options)}>
        {props.selectionMode === 'multiple' ? (
          <Tree
            aria-label={treeLabel}
            mode="none"
            checkable
            checkStrategy="independent"
            checked={props.value}
            onCheckedChange={(checked) => props.onValueChange(checked)}
            onAction={(value) =>
              props.onValueChange(
                props.value.includes(value)
                  ? props.value.filter((item) => item !== value)
                  : [...props.value, value],
              )
            }
            className={treeClassName}
          >
            {renderItems(options)}
          </Tree>
        ) : (
          <Tree
            aria-label={treeLabel}
            value={props.value ?? null}
            onValueChange={(next) => props.onValueChange(next ?? undefined)}
            onAction={() => setOpen(false)}
            expandOnPress={false}
            className={treeClassName}
          >
            {renderItems(options)}
          </Tree>
        )}
        </ScrollArea>
      </PopoverContent>
    </Popover>
  );
}

TreeSelect.displayName = 'TreeSelect';
