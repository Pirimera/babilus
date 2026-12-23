/** The quick reactions, by id. Their names come from `UiLabels.reactions.names`. */
export const QUICK_REACTIONS = {
  thumbsUp: '👍',
  heart: '❤️',
  smile: '😄',
  celebrate: '🎉',
  thinking: '🤔',
  eyes: '👀',
  fire: '🔥',
  check: '✅',
} as const;

export type QuickReactionId = keyof typeof QUICK_REACTIONS;
