/** Language code of a locale tag: `tr-TR` → `tr`; empty → `en`. */
export function localeCode(language: string): string {
  return language.split('-')[0]?.toLowerCase() || 'en';
}

/**
 * Text from a `{ lang: text }` locale map: the requested language (region
 * dropped, so `tr-TR` reads `tr`), then `en`, then the first non-empty value,
 * else `fallback`. Non-blank plain strings pass through; anything else yields
 * `fallback`.
 * Accepts `unknown` so raw jsonb columns need no cast.
 */
export function getLocalizedText(value: unknown, language = 'en', fallback = ''): string {
  if (value == null) return fallback;
  if (typeof value === 'string') return value.trim() ? value : fallback;
  if (typeof value !== 'object' || Array.isArray(value)) return fallback;

  const record = value as Record<string, unknown>;
  const pick = (key: string): string | undefined => {
    const text = record[key];
    return typeof text === 'string' && text.trim() ? text : undefined;
  };
  const code = localeCode(language);
  return (
    pick(code) ??
    pick('en') ??
    Object.keys(record).map(pick).find((text) => text !== undefined) ??
    fallback
  );
}
