import { useState, type ChangeEvent, type ClipboardEvent, type ComponentType, type KeyboardEvent } from 'react';
import { X } from 'lucide-react';
import { cn } from '@publikit/utils';
import { Badge } from '../badge';
import { Input } from '../../parts/input';
import { useComponentLabels } from '../../labels/ui-labels-context';

/** Container shape. `pill` is a compact rounded-full field for filter bars. */
export type TagInputVariant = 'default' | 'pill';

export interface TagInputLabels {
  placeholder?: string;
  /** Accessible label for a tag's remove button. `{tag}` is replaced. Default: `Remove {tag}`. */
  removeTag?: string;
}

export interface TagInputClassNames {
  root?: string;
  tag?: string;
  removeButton?: string;
  removeIcon?: string;
  input?: string;
}

export interface TagInputProps {
  value: string[];
  onValueChange: (value: string[]) => void;
  /** Typing or pasting this character commits a tag. Default: `,`. */
  separator?: string;
  variant?: TagInputVariant;
  disabled?: boolean;
  className?: string;
  classNames?: TagInputClassNames;
  labels?: TagInputLabels;
  /** The icon in each tag's remove button. Default: an X. */
  removeIcon?: ComponentType<{ className?: string; 'aria-hidden'?: boolean }>;
  /** Names the field; prefer a visible `<label htmlFor={id}>` or `aria-labelledby`. */
  id?: string;
  'aria-label'?: string;
  'aria-labelledby'?: string;
}


const VARIANT_ROOT_CLASS_NAMES: Record<TagInputVariant, string> = {
  default: 'min-h-9 rounded-md',
  pill: 'min-h-8 rounded-full',
};

function uniqueAppend(current: string[], next: string[]): string[] {
  const additions = next.filter((tag, index) => !current.includes(tag) && next.indexOf(tag) === index);
  return additions.length > 0 ? [...current, ...additions] : current;
}

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/**
 * Free-text tag input. Enter or the separator commits what is typed, and so
 * does leaving the field; pasted text splits on the separator and on line
 * breaks; Backspace on an empty field removes the last tag. Enter that ends an
 * input method's composition is left to it.
 */
export function TagInput({
  value,
  onValueChange,
  separator = ',',
  variant = 'default',
  disabled,
  className,
  classNames,
  labels: labelsProp,
  removeIcon: RemoveIcon = X,
  id,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
}: TagInputProps) {
  const labels = useComponentLabels('tagInput', labelsProp);
  const [draft, setDraft] = useState('');
  const removeLabel = labels.removeTag;

  const commit = (tags: string[]) => {
    const cleaned = tags.map((tag) => tag.trim()).filter(Boolean);
    const next = uniqueAppend(value, cleaned);
    if (next !== value) onValueChange(next);
    setDraft('');
  };

  const splitter = new RegExp(`${escapeRegExp(separator)}|\\r?\\n`);

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return;
    if (event.key === 'Enter' || event.key === separator) {
      event.preventDefault();
      commit([draft]);
    } else if (event.key === 'Backspace' && draft === '' && value.length > 0) {
      onValueChange(value.slice(0, -1));
    }
  };

  const handleChange = (event: ChangeEvent<HTMLInputElement>) => {
    const next = event.target.value;
    if (next.includes(separator)) {
      commit(next.split(separator));
      return;
    }
    setDraft(next);
  };

  // A text field drops line breaks from what is pasted, so split it first.
  const handlePaste = (event: ClipboardEvent<HTMLInputElement>) => {
    const pasted = event.clipboardData.getData('text');
    if (!splitter.test(pasted)) return;
    event.preventDefault();
    commit([draft, ...pasted.split(splitter)]);
  };

  return (
    <div
      className={cn(
        'flex flex-wrap items-center gap-1.5 border border-input bg-background px-3 py-1.5 focus-within:border-primary',
        VARIANT_ROOT_CLASS_NAMES[variant],
        disabled && 'cursor-not-allowed opacity-50',
        classNames?.root,
        className,
      )}
      data-slot="tag-input"
      data-disabled={disabled ? '' : undefined}
    >
      {value.map((tag) => (
        <Badge
          key={tag}
          variant="status"
          className={cn('flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium', classNames?.tag)}
          data-slot="tag-input-tag"
        >
          {tag}
          <button
            type="button"
            disabled={disabled}
            onClick={() => onValueChange(value.filter((item) => item !== tag))}
            onMouseDown={(event) => event.preventDefault()}
            aria-label={removeLabel.replace('{tag}', tag)}
            className={cn(
              'ms-1 rounded-full p-0.5 transition-colors hover:bg-secondary-foreground/20',
              classNames?.removeButton,
            )}
          >
            <RemoveIcon className={cn('h-3 w-3', classNames?.removeIcon)} aria-hidden />
          </button>
        </Badge>
      ))}
      <Input
        type="text"
        id={id}
        // The placeholder empties once tags exist, so it also names the field when nothing else does.
        aria-label={ariaLabel ?? (ariaLabelledBy || id ? undefined : labels.placeholder)}
        aria-labelledby={ariaLabelledBy}
        value={draft}
        disabled={disabled}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        onPaste={handlePaste}
        onBlur={() => {
          if (draft.trim()) commit([draft]);
        }}
        placeholder={value.length === 0 ? (labels.placeholder) : ''}
        className={cn(
          'h-auto min-w-[120px] flex-1 border-0 bg-transparent p-0 focus-visible:ring-0 focus-visible:ring-offset-0',
          classNames?.input,
        )}
      />
    </div>
  );
}

TagInput.displayName = 'TagInput';
