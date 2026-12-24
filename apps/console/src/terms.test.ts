import { describe, expect, it } from "vitest";

import type { GlossaryEntry } from "./api";
import { addRow, changed, difference, fold, matches, parse, problems, toDraft, toFile, toRow } from "./terms";

const entry = (change: Partial<GlossaryEntry> = {}): GlossaryEntry => ({
  id: "T01",
  variants: ["link"],
  preferred: "bağlantı",
  reason: "Örnek gerekçe.",
  exceptions: ["Link Teknoloji AŞ"],
  ...change,
});
const found = (...entries: GlossaryEntry[]) =>
  [...problems(entries.map(toRow), "tr")].map(([key, list]) => [key, list.map(({ field, blocks }) => `${field} ${blocks}`)]);

describe("problems", () => {
  // The same cases as a_draft_needs_complete_and_searchable_entries in glossary.rs. Outer spaces
  // and empty lines are not here, because the editor removes them.
  it.each([
    [{ id: "T 01" }, "id"],
    [{ variants: [] }, "variants"],
    [{ variants: ["link", "Link"] }, "variants"],
    [{ variants: ["Bağlantı"] }, "variants"],
    [{ variants: ["link."] }, "variants"],
    [{ variants: ["web  site"] }, "variants"],
    [{ variants: ["a".repeat(201)] }, "variants"],
    [{ variants: Array.from({ length: 21 }, (_, index) => `x${index}`) }, "variants"],
    [{ preferred: "" }, "preferred"],
    [{ preferred: "bağ\tlantı" }, "preferred"],
    [{ reason: " " }, "reason"],
    [{ reason: "a".repeat(513) }, "reason"],
    [{ exceptions: ["Link", "Link"] }, "exceptions"],
  ])("shows %j at its field", (change, field) => {
    expect(found(entry(change))).toEqual([[0, [`${field} save`]]]);
  });

  it("accepts a complete entry and 200 characters outside the basic plane", () => {
    expect(found(entry(), entry({ id: "T02", variants: ["𝒳".repeat(200)], preferred: "x" }))).toEqual([]);
  });

  // The same cases as conflicts_name_both_entries in glossary.rs.
  it.each([
    [{ variants: ["LINK"], preferred: "köprü" }, []],
    [{ variants: ["LİNK"], preferred: "köprü" }, [[0, ["variants publish"]], [1, ["variants publish"]]]],
    [{ variants: ["köprü"], preferred: "Link" }, [[1, ["preferred publish"]], [0, ["variants publish"]]]],
    [
      { variants: ["url"], preferred: "adres", exceptions: ["link"] },
      [[1, ["exceptions publish"]], [0, ["variants publish"]]],
    ],
  ])("shows a conflict with %j at both entries", (second, expected) => {
    expect(found(entry(), entry({ id: "T02", exceptions: [], ...second }))).toEqual(expected);
  });

  it("shows a repeated ID at both entries", () => {
    expect(found(entry(), entry({ variants: ["url"] }))).toEqual([[0, ["id save"]], [1, ["id save"]]]);
  });
});

it("compares letters like the gateway", () => {
  expect(fold("İLK Işık", "tr")).toBe("ilk ışık");
  expect(fold("IT", "en")).toBe("it");
  expect(fold("s\u0327ehir\u00a0 I\u0307", "tr")).toBe("şehir i");
});

it("searches in every part of an entry", () => {
  for (const query of ["t01", "LİN", "BAĞ", "gerek", "teknoloji", " "]) expect(matches(entry(), query, "tr"), query).toBe(true);
  expect(matches(entry(), "url", "tr")).toBe(false);
});

it("lists new, changed and removed entries and ignores their order", () => {
  const [a, b, c] = [entry(), entry({ id: "T02" }), entry({ id: "T03" })];
  expect(difference([a, b], [b, a])).toEqual([]);
  const next = { ...a, reason: "Yeni." };
  expect(difference([a, b], [c, next])).toEqual([
    { id: "T03", kind: "added", after: c },
    { id: "T01", kind: "changed", before: a, after: next },
    { id: "T02", kind: "removed", before: b },
  ]);
  expect(difference([entry({ exceptions: undefined })], [entry({ exceptions: [] })])).toEqual([]);
});

describe("drafts", () => {
  const file = { glossary_id: "yayin-tr", language: "tr" as const, entries: [entry(), entry({ id: "T07" })] };

  it("knows what is not saved yet", () => {
    const draft = toDraft(file, "yayin-tr@1", true);
    expect(changed(draft)).toBe(false);
    expect(changed({ ...draft, rows: draft.rows.slice(1) })).toBe(true);
    expect(changed(toDraft(file, "terms.json", false))).toBe(true);
    expect(toFile(draft)).toEqual(file);
  });

  it("never gives a new entry the ID of a removed one", () => {
    const draft = toDraft(file, "yayin-tr@1", true);
    const next = addRow({ ...draft, rows: draft.rows.slice(0, 1) });
    expect(next.rows.map((row) => row.id)).toEqual(["T08", "T01"]);
    expect(addRow({ ...next, rows: next.rows.slice(1) }).rows[0]!.id).toBe("T09");
  });
});

describe("files", () => {
  const good = { glossary_id: "yayin-tr", language: "tr", entries: [entry()] };

  it("reads the documented format back without a change", () => {
    expect(parse(JSON.stringify(good))).toEqual(good);
    const { exceptions: _, ...short } = entry();
    expect(parse(JSON.stringify({ ...good, entries: [short] })).entries[0]!.exceptions).toEqual([]);
  });

  it.each([
    ["{", "not valid JSON"],
    ["[]", "one glossary object"],
    [JSON.stringify({ ...good, tenant_id: "x" }), "unknown field “tenant_id”"],
    [JSON.stringify({ ...good, language: "de" }), "language"],
    [JSON.stringify({ ...good, entries: Array(501).fill(entry()) }), "501 entries"],
    [JSON.stringify({ ...good, entries: [entry(), { ...entry({ id: "T02" }), note: "x" }] }), "Entry 2 (T02)"],
    [JSON.stringify({ ...good, entries: [{ ...entry(), variants: "link" }] }), "variants"],
    [JSON.stringify({ ...good, entries: [entry({ variants: ["a\nb"] })] }), "variants"],
    [JSON.stringify({ ...good, entries: [entry({ reason: "a\nb" })] }), "line break in “reason”"],
  ])("refuses %s", (text, message) => {
    expect(() => parse(text)).toThrow(message);
  });
});
