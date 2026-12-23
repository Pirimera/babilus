import { useMemo, useState, type ComponentType } from 'react';
import { Check, ChevronsUpDown, Languages } from 'lucide-react';
import { cn } from '@publikit/utils';
import { Button } from '../../parts/button';
import { Popover, PopoverContent, PopoverTrigger } from '../../parts/popover';
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '../../parts/command';
import { useComponentLabels } from '../../labels/ui-labels-context';

/**
 * Font stack that renders flag emojis consistently across platforms
 * (notably Windows, which otherwise shows region letters).
 */
const EMOJI_FONT_FAMILY =
  'Apple Color Emoji, Segoe UI Emoji, Segoe UI Symbol, Noto Color Emoji, EmojiOne Color, Android Emoji, emoji';

export interface LanguageSelectorOption {
  /** Flag emoji (optional – hidden when `showFlag` is false or value is empty). */
  flag?: string;
  /** Human-readable language name, pre-translated by the consumer. */
  name: string;
}

/**
 * Controls what text is shown for each language.
 * - `name`: the language name (e.g. "English")
 * - `code`: the uppercased code (e.g. "EN")
 * - `both`: name with code (e.g. "English (EN)")
 */
export type LanguageSelectorDisplay = 'name' | 'code' | 'both';

export interface LanguageSelectorClassNames {
  root?: string;
  trigger?: string;
  leadingIcon?: string;
  flag?: string;
  value?: string;
  chevron?: string;
  content?: string;
  search?: string;
  empty?: string;
  group?: string;
  item?: string;
  itemFlag?: string;
  itemLabel?: string;
  check?: string;
}

export interface LanguageSelectorLabels {
  /** Trigger text when no value is selected. */
  placeholder?: string;
  /** Placeholder for the search input (only relevant when `searchable`). */
  searchPlaceholder?: string;
  /** Text shown when a search yields no results. */
  empty?: string;
}

export interface LanguageSelectorSlots {
  /**
   * Leading icon component rendered in the trigger. Defaults to the `Languages`
   * icon. Pass `null` to hide it entirely.
   */
  leadingIcon?: ComponentType<{ className?: string }> | null;
}

export interface LanguageSelectorProps {
  /** Selected language code (key of `languages`). */
  value: string;
  /** Called with the newly selected language code. */
  onValueChange: (value: string) => void;
  /** Map of language code → option. */
  languages: Record<string, LanguageSelectorOption>;
  /** Show the flag emoji in the trigger and list. Defaults to `true`. */
  showFlag?: boolean;
  /** What text to display for each language. Defaults to `'name'`. */
  display?: LanguageSelectorDisplay;
  /** Render a search input to filter the list. Defaults to `false`. */
  searchable?: boolean;
  /** Disable the control. */
  disabled?: boolean;
  className?: string;
  classNames?: LanguageSelectorClassNames;
  labels?: LanguageSelectorLabels;
  slots?: LanguageSelectorSlots;
  /** Names the trigger; by default it reads "Select language, English". */
  id?: string;
  'aria-label'?: string;
  'aria-labelledby'?: string;
}

function formatLabel(
  code: string,
  option: LanguageSelectorOption,
  display: LanguageSelectorDisplay
): string {
  switch (display) {
    case 'code':
      return code.toUpperCase();
    case 'both':
      return `${option.name} (${code.toUpperCase()})`;
    case 'name':
      return option.name;
    default: {
      const _exhaustive: never = display;
      return _exhaustive;
    }
  }
}

/**
 * Accessible language picker: a button opening a popover with a Command list
 * (the searchable combobox lives inside the popover). Supports optional flag display, name/code/both label
 * modes, and an optional search field — all toggled via props.
 *
 * The component is i18n-agnostic: pass pre-translated `languages` names and
 * `labels`. Styling can be overridden per-slot via `classNames`.
 *
 * @example
 * ```tsx
 * <LanguageSelector
 *   value={lang}
 *   onValueChange={setLang}
 *   languages={{ en: { flag: '🇺🇸', name: 'English' }, tr: { flag: '🇹🇷', name: 'Türkçe' } }}
 *   searchable
 *   display="both"
 * />
 * ```
 */
export function LanguageSelector({
  value,
  onValueChange,
  languages,
  showFlag = true,
  display = 'name',
  searchable = false,
  disabled = false,
  className,
  classNames,
  labels: labelsProp,
  slots,
  id,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
}: LanguageSelectorProps) {
  const labels = useComponentLabels('languageSelector', labelsProp);
  const [open, setOpen] = useState(false);

  const entries = useMemo(() => Object.entries(languages), [languages]);
  const selected = languages[value];

  const hasLeadingIconSlot = slots
    ? Object.prototype.hasOwnProperty.call(slots, 'leadingIcon')
    : false;
  const LeadingIcon = hasLeadingIconSlot ? slots?.leadingIcon : Languages;

  const placeholder = labels.placeholder;

  return (
    <div className={cn('w-full', classNames?.root, className)} data-slot="language-selector">
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger
          render={
            <Button
              type="button"
              variant="outline"
              id={id}
              aria-label={ariaLabel}
              aria-labelledby={ariaLabelledBy}
              disabled={disabled}
              className={cn('h-8 w-full justify-between gap-2 font-normal', classNames?.trigger)}
            >
              <span className="flex min-w-0 items-center gap-2">
                {LeadingIcon ? (
                  <LeadingIcon
                    className={cn('h-4 w-4 shrink-0 text-muted-foreground', classNames?.leadingIcon)}
                  />
                ) : null}
                {showFlag && selected?.flag ? (
                  <span
                    className={cn('text-base leading-none', classNames?.flag)}
                    style={{ fontFamily: EMOJI_FONT_FAMILY }}
                    data-slot="language-selector-flag"
                    aria-hidden
                  >
                    {selected.flag}
                  </span>
                ) : null}
                <span className={cn('truncate', classNames?.value)} data-slot="language-selector-value">
                  {selected && !ariaLabel && !ariaLabelledBy ? (
                    <span className="sr-only">{`${placeholder}, `}</span>
                  ) : null}
                  {selected ? formatLabel(value, selected, display) : placeholder}
                </span>
              </span>
              <ChevronsUpDown
                className={cn('h-4 w-4 shrink-0 opacity-50', classNames?.chevron)}
                aria-hidden
              />
            </Button>
          }
        />
        <PopoverContent
          align="start"
          className={cn(
            'w-(--anchor-width) min-w-[200px] p-0',
            classNames?.content
          )}
        >
          <Command>
            {searchable ? (
              <CommandInput
                aria-label={labels.searchPlaceholder}
                placeholder={labels.searchPlaceholder}
                className={classNames?.search}
              />
            ) : null}
            <CommandEmpty className={classNames?.empty}>
              {labels.empty}
            </CommandEmpty>
            <CommandList>
              <CommandGroup className={classNames?.group}>
                {entries.map(([code, option]) => {
                  const isSelected = code === value;
                  return (
                    <CommandItem
                      key={code}
                      value={code}
                      keywords={[option.name]}
                      onSelect={() => {
                        onValueChange(code);
                        setOpen(false);
                      }}
                      className={cn('gap-2', classNames?.item)}
                    >
                      {showFlag && option.flag ? (
                        <span
                          className={cn('text-base leading-none', classNames?.itemFlag)}
                          style={{ fontFamily: EMOJI_FONT_FAMILY }}
                          data-slot="language-selector-item-flag"
                        >
                          {option.flag}
                        </span>
                      ) : null}
                      <span
                        className={cn('flex-1 truncate', classNames?.itemLabel)}
                        data-slot="language-selector-item-label"
                      >
                        {formatLabel(code, option, display)}
                      </span>
                      <Check
                        className={cn(
                          'h-4 w-4 shrink-0',
                          isSelected ? 'opacity-100' : 'opacity-0',
                          classNames?.check
                        )}
                      />
                    </CommandItem>
                  );
                })}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  );
}
