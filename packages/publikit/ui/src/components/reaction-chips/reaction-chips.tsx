import type { ReactNode } from 'react';
import { SmilePlus } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '../../parts/popover';
import { cn } from '@publikit/utils';
import { QUICK_REACTIONS, type QuickReactionId } from './quick-reactions';
import { useComponentLabels } from '../../labels/ui-labels-context';

/** One emoji and who reacted with it. */
export interface Reaction {
  emoji: string;
  count: number;
  /** Names shown on hover. */
  users: string[];
  /** Whether the current viewer has this reaction. */
  active?: boolean;
}

export interface ReactionLabels {
  /** The picker's icon-only trigger. */
  add?: string;
  /** Quick reaction names, by id. Replaces the whole map when given. */
  names?: Record<QuickReactionId, string>;
}

export interface ReactionChipsProps {
  reactions: Reaction[];
  /** Omit for read-only chips (viewers who cannot react). */
  onToggle?: (emoji: string) => void;
  /** Row alignment; chat bubbles use `end` for the viewer's own messages. */
  align?: 'start' | 'end';
  /** `sm` for dense rails, `md` for chat bubbles. */
  size?: 'sm' | 'md';
  /** Rendered after the chips, e.g. an add-reaction trigger. */
  trailing?: ReactNode;
  className?: string;
}

/** The reactions on a comment or a message, as toggle chips. Renders nothing without reactions. */
export function ReactionChips({
  reactions,
  onToggle,
  align = 'start',
  size = 'sm',
  trailing,
  className,
}: ReactionChipsProps) {
  if (reactions.length === 0) return null;

  return (
    <div
      className={cn(
        'flex flex-wrap gap-1',
        align === 'end' ? 'justify-end' : 'justify-start',
        className,
      )}
    >
      {reactions.map((reaction) => {
        const chipClass = cn(
          'inline-flex items-center rounded-full border px-1.5 py-0.5 transition-colors',
          size === 'md' ? 'gap-0.5 text-xs' : 'gap-1 text-[10px]',
          reaction.active
            ? 'border-primary/30 bg-primary/10 text-primary'
            : 'border-border/50 bg-muted/50 text-muted-foreground',
          onToggle && !reaction.active && 'hover:bg-muted',
        );
        const content = (
          <>
            <span>{reaction.emoji}</span>
            <span className={cn('font-medium', size === 'md' && 'text-[10px]')}>
              {reaction.count}
            </span>
          </>
        );
        return onToggle ? (
          <button
            key={reaction.emoji}
            type="button"
            onClick={() => onToggle(reaction.emoji)}
            aria-pressed={Boolean(reaction.active)}
            className={chipClass}
            title={reaction.users.join(', ')}
          >
            {content}
          </button>
        ) : (
          <span key={reaction.emoji} className={chipClass} title={reaction.users.join(', ')}>
            {content}
          </span>
        );
      })}
      {trailing}
    </div>
  );
}

export interface ReactionPickerProps {
  onPick: (emoji: string) => void;
  /** Defaults to `QUICK_REACTIONS`, named by `labels.names`. */
  emojis?: ReadonlyArray<{ emoji: string; label: string }>;
  className?: string;
  labels?: ReactionLabels;
}

/** A small popover of quick reactions behind an icon-only trigger. */
export function ReactionPicker({
  onPick,
  emojis: emojisProp,
  className,
  labels: labelsProp,
}: ReactionPickerProps) {
  const { add, names } = useComponentLabels('reactions', labelsProp);
  const emojis =
    emojisProp ??
    (Object.keys(QUICK_REACTIONS) as QuickReactionId[]).map((id) => ({
      emoji: QUICK_REACTIONS[id],
      label: names[id],
    }));
  return (
    <Popover>
      <PopoverTrigger
        render={
          <button
            type="button"
            aria-label={add}
            className={cn(
              'flex items-center gap-1 rounded p-1 text-[10px] text-muted-foreground transition-colors hover:bg-muted/50 hover:text-foreground',
              className,
            )}
          >
            <SmilePlus className="h-3 w-3" aria-hidden="true" />
          </button>
        }
      />
      <PopoverContent
        className="w-auto border border-border bg-popover p-1.5 shadow-lg"
        align="start"
        side="top"
        sideOffset={4}
      >
        <div className="flex gap-0.5">
          {emojis.map((item) => (
            <button
              key={item.emoji}
              type="button"
              onClick={() => onPick(item.emoji)}
              className="rounded p-1.5 text-base transition-colors hover:bg-muted"
              aria-label={item.label}
              title={item.label}
            >
              {item.emoji}
            </button>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
}
