import { Children, type ReactNode } from 'react';
import { cn } from '@publikit/utils';
import { Avatar, AvatarFallback } from '../../parts/avatar';
import { useUiLabels } from '../../labels/ui-labels-context';

export interface AvatarGroupProps {
  /** The avatars (`Avatar` elements), first on top of the stack. */
  children: ReactNode;
  /** Shown at most; the rest fold into a "+N" avatar. */
  max?: number;
  /**
   * Classes for every avatar's ring, which separates overlapping avatars; match
   * the surface the group sits on (`ring-card` on a card).
   */
  ringClassName?: string;
  /** Classes of the "+N" avatar, e.g. its size to match the others. */
  overflowClassName?: string;
  /** Name of the "+N" avatar; defaults to `useUiLabels().avatarGroupMore`. */
  moreLabel?: (count: number) => string;
  className?: string;
}

/**
 * Overlapping avatars for the people on an item (assignees, participants),
 * with a "+N" avatar for those past `max`. Size the avatars themselves; the
 * group only stacks them, in reading order (Tailwind's space utilities are logical, so it follows right-to-left).
 */
export function AvatarGroup({ children, max = 3, ringClassName = 'ring-background', overflowClassName, moreLabel, className }: AvatarGroupProps) {
  const labels = useUiLabels();
  const avatars = Children.toArray(children);
  const shown = avatars.slice(0, Math.max(0, max));
  const hidden = avatars.length - shown.length;
  const label = (moreLabel ?? labels.avatarGroupMore)(hidden);

  return (
    <div data-slot="avatar-group" className={cn('flex items-center -space-x-1.5', className)}>
      {shown.map((avatar, index) => (
        <span key={index} className={cn('flex rounded-full ring-2', ringClassName)}>
          {avatar}
        </span>
      ))}
      {hidden > 0 && (
        <span className={cn('flex rounded-full ring-2', ringClassName)}>
          <Avatar size="sm" role="img" aria-label={label} title={label} className={overflowClassName}>
            <AvatarFallback aria-hidden className="text-[10px] font-medium text-muted-foreground">
              +{hidden}
            </AvatarFallback>
          </Avatar>
        </span>
      )}
    </div>
  );
}
