import { useMemo } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '@publikit/utils';
import { Button } from '../../parts/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '../../parts/dropdown-menu';
import { useComponentLabels } from '../../labels/ui-labels-context';

export interface CascaderOption {
  value: string;
  label: string;
  children?: CascaderOption[];
}

/** Trigger shape. `pill` is a compact rounded-full trigger for filter bars. */
export type CascaderVariant = 'default' | 'pill';

export interface CascaderLabels {
  placeholder?: string;
}

export interface CascaderClassNames {
  trigger?: string;
  popover?: string;
  option?: string;
  optionSelected?: string;
}

export interface CascaderProps {
  options: CascaderOption[];
  value?: string;
  onValueChange: (value: string | undefined) => void;
  /** Joins the selected path in the trigger. Default: ` > `. */
  separator?: string;
  variant?: CascaderVariant;
  disabled?: boolean;
  className?: string;
  classNames?: CascaderClassNames;
  labels?: CascaderLabels;
}


const VARIANT_TRIGGER_CLASS_NAMES: Record<CascaderVariant, string> = {
  default: 'w-48 justify-between font-normal',
  pill:
    'h-8 w-36 justify-between rounded-full text-sm font-normal focus:ring-0 focus:ring-offset-0 focus:border-primary',
};

function findOptionPath(
  options: CascaderOption[],
  target: string,
  path: CascaderOption[] = [],
): CascaderOption[] | null {
  for (const option of options) {
    const nextPath = [...path, option];
    if (option.value === target) return nextPath;
    if (option.children) {
      const found = findOptionPath(option.children, target, nextPath);
      if (found) return found;
    }
  }
  return null;
}

/** Hierarchical picker: branches open as submenus and choosing a leaf commits it. */
export function Cascader({
  options,
  value,
  onValueChange,
  separator = ' > ',
  variant = 'default',
  disabled,
  className,
  classNames,
  labels: labelsProp,
}: CascaderProps) {
  const labels = useComponentLabels('cascader', labelsProp);
  const committedPath = useMemo(
    () => (value ? (findOptionPath(options, value) ?? []) : []),
    [value, options],
  );
  const selectedBranches = useMemo(
    () => new Set(committedPath.slice(0, -1).map((option) => option.value)),
    [committedPath],
  );

  const triggerLabel =
    committedPath.length > 0
      ? committedPath.map((option) => option.label).join(separator)
      : (labels.placeholder);

  const renderLevel = (level: CascaderOption[]) => (
    <DropdownMenuRadioGroup value={value ?? null} onValueChange={(next) => onValueChange(next)}>
      {level.map((option) =>
        option.children?.length ? (
          <DropdownMenuSub key={option.value}>
            <DropdownMenuSubTrigger
              className={cn(
                classNames?.option,
                selectedBranches.has(option.value) && cn('font-medium', classNames?.optionSelected),
              )}
            >
              {option.label}
            </DropdownMenuSubTrigger>
            <DropdownMenuSubContent className={cn('max-h-[300px] min-w-48', classNames?.popover)}>
              {renderLevel(option.children)}
            </DropdownMenuSubContent>
          </DropdownMenuSub>
        ) : (
          <DropdownMenuRadioItem
            key={option.value}
            value={option.value}
            closeOnSelect
            className={cn(classNames?.option, value === option.value && classNames?.optionSelected)}
          >
            {option.label}
          </DropdownMenuRadioItem>
        ),
      )}
    </DropdownMenuRadioGroup>
  );

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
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
      <DropdownMenuContent
        align="start"
        className={cn('max-h-[300px] w-(--anchor-width) min-w-48', classNames?.popover)}
      >
        {renderLevel(options)}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

Cascader.displayName = 'Cascader';
