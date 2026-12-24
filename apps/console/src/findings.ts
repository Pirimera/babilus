import type { Field, Finding, Span } from "./api";

export type Letter = "A" | "B";

/** A piece of one field and the numbers of the findings that mark it. */
export type Segment = { text: string; findings: number[] };

/** Offsets from the gateway count Unicode code points. JavaScript strings count UTF-16 units. */
export const points = (text: string) => Array.from(text);

const fits = (source: string[], span: Span) =>
  span.start < span.end && span.end <= source.length && source.slice(span.start, span.end).join("") === span.text;

/** Null when a span does not match the text, because a nearby position would mark the wrong words. */
export function segments(text: string, field: Field, findings: Finding[]): Segment[] | null {
  const source = points(text);
  const spans = findings.flatMap((finding, index) =>
    finding.spans.filter((span) => span.field === field).map((span) => ({ span, number: index + 1 })),
  );
  if (!spans.every(({ span }) => fits(source, span))) return null;
  const edges = [...new Set([0, source.length, ...spans.flatMap(({ span }) => [span.start, span.end])])].sort(
    (a, b) => a - b,
  );
  return edges.slice(1).map((end, index) => {
    const start = edges[index]!;
    const covering = spans.filter(({ span }) => span.start <= start && end <= span.end);
    return { text: source.slice(start, end).join(""), findings: [...new Set(covering.map(({ number }) => number))] };
  });
}

const overlap = (a: Span, b: Span) => a.field === b.field && a.start < b.end && b.start < a.end;

/** The same kind at the same places. The reasons may differ, and so may the exact edges of a mark. */
const same = (a: Finding, b: Finding) =>
  a.kind === b.kind &&
  a.spans.every((span) => b.spans.some((other) => overlap(span, other))) &&
  b.spans.every((span) => a.spans.some((other) => overlap(span, other)));

export type Comparison = { both: [number, number][]; onlyA: number[]; onlyB: number[] };

/**
 * Finding numbers start at 1. Each finding belongs to at most one pair. The number of pairs is the
 * largest possible, so the order in which a model lists its findings does not change the counts.
 */
export function compare(a: Finding[], b: Finding[]): Comparison {
  const partners = new Map<number, number>();
  // Take a free match, or move the finding that holds one to another match.
  const place = (index: number, tried: Set<number>): boolean =>
    b.some((finding, other) => {
      if (tried.has(other) || !same(a[index]!, finding)) return false;
      tried.add(other);
      const holder = partners.get(other);
      if (holder !== undefined && !place(holder, tried)) return false;
      partners.set(other, index);
      return true;
    });
  const onlyA = [...a.keys()].filter((index) => !place(index, new Set())).map((index) => index + 1);
  const both = [...partners].map(([other, index]): [number, number] => [index + 1, other + 1]);
  return {
    both: both.sort(([left], [right]) => left - right),
    onlyA,
    onlyB: [...b.keys()].filter((other) => !partners.has(other)).map((other) => other + 1),
  };
}