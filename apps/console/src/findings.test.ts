import { expect, it } from "vitest";

import type { Finding, Span } from "./api";
import { examples } from "./examples";
import { compare, points, segments } from "./findings";

function span(source: string, text: string, field: Span["field"] = "body"): Span {
  const start = points(source.slice(0, source.indexOf(text))).length;
  return { field, start, end: start + points(text).length, text };
}

const finding = (spans: Span[], kind = "meaning_conflict"): Finding => ({
  kind,
  severity: "major",
  action: "review",
  spans,
  replacement: null,
  reason: "Kaynağı kontrol edin.",
});

const marked = (text: string, findings: Finding[]) =>
  segments(text, "body", findings)
    ?.filter((part) => part.findings.length)
    .map((part) => [part.text, part.findings]);

it("marks code points after emoji, joined emoji, combining marks and Turkish letters", () => {
  const text = "🎪 Iğdır’da şölen.\nCafe\u0301 önünde 40 stant 👩‍🏫, sonra 45 stant.";
  const spans = [span(text, "40 stant"), span(text, "45 stant")];
  // UTF-16 offsets would be larger here, so a mix-up cannot pass.
  expect(spans[0]!.start).toBeLessThan(text.indexOf("40 stant"));
  expect(marked(text, [finding(spans)])).toEqual([
    ["40 stant", [1]],
    ["45 stant", [1]],
  ]);
  expect(segments(text, "body", [finding(spans)])!.map((part) => part.text).join("")).toBe(text);
});

it("uses the offsets that the gateway reports for the pack's emoji example", () => {
  const { text } = examples.find(({ id }) => id === "PRF-03")!;
  const reported = [
    { field: "body", start: 41, end: 49, text: "40 stant" },
    { field: "body", start: 69, end: 77, text: "45 stant" },
  ] as Span[];
  expect(marked(text.body, [finding(reported)])).toEqual([
    ["40 stant", [1]],
    ["45 stant", [1]],
  ]);
});

it("splits overlapping findings and ignores the other field", () => {
  const text = "Zirve 13 Mayıs’ta";
  const findings = [
    finding([span(text, "13 Mayıs"), { field: "title", start: 0, end: 1, text: "x" }]),
    finding([span(text, "Zirve 13")]),
  ];
  expect(marked(text, findings)).toEqual([
    ["Zirve ", [2]],
    ["13", [1, 2]],
    [" Mayıs", [1]],
  ]);
});

it("refuses to mark a position that does not hold the reported text", () => {
  const text = "🎪 13 Mayıs";
  for (const bad of [
    { field: "body", start: 3, end: 11, text: "13 Mayıs" },
    { field: "body", start: 2, end: 99, text: "13 Mayıs" },
    { field: "body", start: 2, end: 2, text: "" },
  ] as Span[]) {
    expect(segments(text, "body", [finding([bad])])).toBeNull();
  }
});

it("pairs findings by place and kind, each one once", () => {
  const text = "12 Mayıs’ta ve 13 Mayıs, 40 stant ve 45 stant";
  const dates = finding([span(text, "12 Mayıs"), span(text, "13 Mayıs")]);
  const wider = { ...finding([span(text, "13 Mayıs"), span(text, "12 Mayıs’ta")]), reason: "Başka bir açıklama" };
  const stands = finding([span(text, "40 stant"), span(text, "45 stant")]);
  const mixed = finding([span(text, "12 Mayıs"), span(text, "45 stant")]);
  expect(compare([stands, dates], [wider, mixed])).toEqual({ both: [[2, 1]], onlyA: [1], onlyB: [2] });
  expect(compare([dates, dates], [wider])).toEqual({ both: [[1, 1]], onlyA: [2], onlyB: [] });
  expect(compare([dates], [{ ...dates, kind: "other" }]).both).toEqual([]);
  expect(compare([], [])).toEqual({ both: [], onlyA: [], onlyB: [] });
});

it("finds the same number of pairs in any order", () => {
  const text = "12 Mayıs’ta 40 stant";
  const [whole, date, stands] = [text, "12 Mayıs", "40 stant"].map((part) => finding([span(text, part)])) as [
    Finding,
    Finding,
    Finding,
  ];
  const all = { onlyA: [], onlyB: [] };
  expect(compare([whole, date], [date, stands])).toEqual({ both: [[1, 2], [2, 1]], ...all });
  expect(compare([date, whole], [date, stands])).toEqual({ both: [[1, 1], [2, 2]], ...all });
  expect(compare([whole, date], [stands, date])).toEqual({ both: [[1, 1], [2, 2]], ...all });
});
