import type { GlossaryConflict, GlossaryEntry, GlossaryFile, Language } from "./api";
import { points } from "./findings";

export const MAX_ENTRIES = 500;
export const MAX_SAMPLE = 4096;
/** The gateway's proxy accepts requests up to one megabyte. */
export const MAX_FILE = 1_000_000;
const MAX_FORMS = 20;
const MAX_TERM = 200;
const MAX_REASON = 512;

/** One entry in the editor. Lists have one term per line. `key` stays the same when the ID changes. */
export type Row = { key: number; id: string; variants: string; preferred: string; reason: string; exceptions: string };
export type RowField = Exclude<keyof Row, "key">;

export type Draft = {
  /** Where the entries came from, such as `yayin-tr@4` or a file name. */
  source: string | null;
  /** False for a new glossary and an imported file. */
  fixed: boolean;
  glossary_id: string;
  language: Language;
  rows: Row[];
  /** IDs of the source. A new entry never reuses one, because findings refer to them. */
  used: string[];
  /** The content at the start, to notice unsaved changes. */
  start: string;
};

/** `save` problems are refused by the gateway. A draft with a `publish` problem can only be stored. */
export type Problem = { field: RowField; message: string; blocks: "save" | "publish"; empty?: boolean };

const WORD = /[\p{Alphabetic}\p{N}_\u0300-\u036f]/u;
const COMPOSED: Record<string, string> = {
  "c\u0327": "ç",
  "s\u0327": "ş",
  "g\u0306": "ğ",
  "o\u0308": "ö",
  "u\u0308": "ü",
  "i\u0307": "i",
  "ı\u0307": "i",
  "a\u0302": "â",
  "i\u0302": "î",
  "ı\u0302": "î",
  "u\u0302": "û",
};

function lower(letter: string, turkish: boolean) {
  if (letter === "I" && turkish) return "ı";
  if (letter === "İ") return "i";
  const small = letter.toLowerCase();
  return points(small).length === 1 ? small : letter;
}

/**
 * The form in which the gateway compares terms, see glossary/matching.rs. The gateway checks every
 * draft again. This copy only shows a problem at its entry before the draft is sent.
 */
export function fold(text: string, language: Language): string {
  const out: string[] = [];
  for (const raw of points(text)) {
    const letter = /\p{White_Space}/u.test(raw) ? " " : lower(raw, language === "tr");
    const last = out.at(-1);
    if (last === " " && letter === " ") continue;
    const joined = last && COMPOSED[last + letter];
    if (joined) out[out.length - 1] = joined;
    else out.push(letter);
  }
  return out.join("");
}

const lines = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

export const toEntry = (row: Row): Required<GlossaryEntry> => ({
  id: row.id.trim(),
  variants: lines(row.variants),
  preferred: row.preferred.trim(),
  reason: row.reason.trim(),
  exceptions: lines(row.exceptions),
});

export const toRow = (entry: GlossaryEntry, key: number): Row => ({
  key,
  id: entry.id,
  variants: entry.variants.join("\n"),
  preferred: entry.preferred,
  reason: entry.reason,
  exceptions: (entry.exceptions ?? []).join("\n"),
});

export const toFile = ({ glossary_id, language, rows }: Pick<Draft, "glossary_id" | "language" | "rows">): GlossaryFile => ({
  glossary_id: glossary_id.trim(),
  language,
  entries: rows.map(toEntry),
});

const content = (draft: Omit<Draft, "start">) => JSON.stringify(toFile(draft));

export const changed = (draft: Draft) => content(draft) !== draft.start;

/** An imported file counts as a change from the start, because it is stored nowhere yet. */
export function toDraft(file: GlossaryFile, source: string | null, fixed: boolean): Draft {
  const rows = file.entries.map(toRow);
  const draft = { ...file, source, fixed, rows, used: rows.map((row) => row.id) };
  return { ...draft, start: source && !fixed ? "" : content(draft) };
}

export const emptyDraft = () => toDraft({ glossary_id: "", language: "tr", entries: [] }, null, false);

export function addRow(draft: Draft): Draft {
  const numbers = [...draft.used, ...draft.rows.map((row) => row.id)].map((id) => Number(/^T(\d{1,9})$/.exec(id)?.[1] ?? 0));
  const id = `T${String(Math.max(0, ...numbers) + 1).padStart(2, "0")}`;
  const key = Math.max(-1, ...draft.rows.map((row) => row.key)) + 1;
  const row = { key, id, variants: "", preferred: "", reason: "", exceptions: "" };
  return { ...draft, used: [...draft.used, id], rows: [row, ...draft.rows] };
}

function termProblem(term: string): string | undefined {
  const letters = points(term);
  if (letters.length > MAX_TERM) return `Use at most ${MAX_TERM} characters for one term.`;
  if (/\p{Cc}|[\u2028\u2029]|\p{White_Space}{2}/u.test(term)) return `“${term}” has two spaces in a row or a hidden character.`;
  if (!WORD.test(letters[0] ?? "") || !WORD.test(letters.at(-1) ?? "")) {
    return `“${term}” must start and end with a letter or a digit.`;
  }
  return undefined;
}

const repeated = (list: string[]) => list.find((item, index) => list.indexOf(item) !== index);

/** Every problem by row key, at each entry that takes part in it. */
export function problems(rows: Row[], language: Language): Map<number, Problem[]> {
  const found = new Map<number, Problem[]>();
  const items = rows.map((row) => ({ key: row.key, entry: toEntry(row) }));
  type Item = (typeof items)[number];
  const add = (key: number, field: RowField, message: string, blocks: Problem["blocks"] = "save", empty?: boolean) => {
    const list = found.get(key) ?? [];
    if (!list.some((problem) => problem.message === message)) list.push({ field, message, blocks, empty });
    found.set(key, list);
  };
  const owners = new Map<string, { item: Item; term: string }[]>();
  const exact = new Map<string, Item[]>();
  const ids = new Map<string, number>();
  for (const { entry } of items) ids.set(entry.id, (ids.get(entry.id) ?? 0) + 1);

  for (const item of items) {
    const { key, entry } = item;
    if (!/^[A-Za-z0-9_-]{1,32}$/.test(entry.id)) {
      add(key, "id", "Use 1 to 32 letters without accents, digits, - or _.");
    } else if (ids.get(entry.id)! > 1) {
      add(key, "id", `Another entry has the ID ${entry.id} too.`);
    }
    for (const field of ["variants", "exceptions"] as const) {
      if (entry[field].length > MAX_FORMS) add(key, field, `Use at most ${MAX_FORMS} lines.`);
      for (const term of entry[field]) {
        const problem = termProblem(term);
        if (problem) add(key, field, problem);
      }
    }
    if (entry.variants.length === 0) add(key, "variants", "Enter at least one unwanted form.", "save", true);
    if (!entry.preferred) add(key, "preferred", "Enter the preferred form.", "save", true);
    const preferredProblem = entry.preferred && termProblem(entry.preferred);
    if (preferredProblem) add(key, "preferred", preferredProblem);
    if (!entry.reason) add(key, "reason", "Enter a reason. Editors see it with each finding.", "save", true);
    if (points(entry.reason).length > MAX_REASON) add(key, "reason", `Use at most ${MAX_REASON} characters.`);
    if (/\p{Cc}/u.test(entry.reason)) add(key, "reason", "The reason has a hidden character.");

    const folded = entry.variants.map((term) => fold(term, language));
    const twice = repeated(folded);
    if (twice !== undefined) {
      add(key, "variants", `“${entry.variants[folded.lastIndexOf(twice)]}” is listed twice. Upper and lower case count as one form.`);
    }
    if (entry.preferred && folded.includes(fold(entry.preferred, language))) {
      add(key, "variants", `“${entry.preferred}” is also the preferred form of this entry.`);
    }
    const again = repeated(entry.exceptions);
    if (again !== undefined) add(key, "exceptions", `“${again}” is listed twice.`);

    for (const [index, term] of [...new Set(folded)].entries()) {
      owners.set(term, [...(owners.get(term) ?? []), { item, term: entry.variants[index]! }]);
    }
    for (const term of new Set(entry.variants)) exact.set(term, [...(exact.get(term) ?? []), item]);
  }

  for (const list of owners.values()) {
    for (const { item, term } of list) {
      for (const { item: other } of list) {
        if (other !== item) add(item.key, "variants", `“${term}” is also an unwanted form in ${other.entry.id}.`, "publish");
      }
    }
  }
  for (const { key, entry } of items) {
    for (const { item: owner } of (entry.preferred && owners.get(fold(entry.preferred, language))) || []) {
      if (owner.key === key) continue;
      add(key, "preferred", `“${entry.preferred}” is an unwanted form in ${owner.entry.id}.`, "publish");
      add(owner.key, "variants", `“${entry.preferred}” is the preferred form of ${entry.id}.`, "publish");
    }
    for (const term of entry.exceptions) {
      for (const owner of exact.get(term) ?? []) {
        const place = owner.key === key ? "this entry" : owner.entry.id;
        add(key, "exceptions", `“${term}” is an unwanted form in ${place}, so it cannot stay unchanged.`, "publish");
        if (owner.key !== key) add(owner.key, "variants", `“${term}” is an exception in ${entry.id}.`, "publish");
      }
    }
  }
  return found;
}

/** What the gateway says about a pair of entries that prevents publication. */
export const CONFLICTS: Record<GlossaryConflict["reason"], string> = {
  SAME_VARIANT: "both have the same unwanted form",
  PREFERRED_IS_VARIANT: "an unwanted form of the first is the preferred form of the second",
  EXCEPTION_IS_VARIANT: "an unwanted form of the first is an exception in the second",
};

export type Change = { id: string; kind: "added" | "removed" | "changed"; before?: GlossaryEntry; after?: GlossaryEntry };

export const FIELDS = [
  ["variants", "Unwanted forms"],
  ["preferred", "Preferred form"],
  ["reason", "Reason"],
  ["exceptions", "Exceptions"],
] as const;

export const shown = (entry: GlossaryEntry, field: (typeof FIELDS)[number][0]) => {
  const value = entry[field] ?? [];
  return typeof value === "string" ? value : value.join(", ");
};

/** Entries are matched by ID. Their order has no effect on a check and is not a change. */
export function difference(before: GlossaryEntry[], after: GlossaryEntry[]): Change[] {
  const old = new Map(before.map((entry) => [entry.id, entry]));
  const now = new Set(after.map((entry) => entry.id));
  return [
    ...after.flatMap((entry): Change[] => {
      const previous = old.get(entry.id);
      if (!previous) return [{ id: entry.id, kind: "added", after: entry }];
      const same = FIELDS.every(([field]) => shown(previous, field) === shown(entry, field));
      return same ? [] : [{ id: entry.id, kind: "changed", before: previous, after: entry }];
    }),
    ...before
      .filter((entry) => !now.has(entry.id))
      .map((entry): Change => ({ id: entry.id, kind: "removed", before: entry })),
  ];
}

export function matches(entry: GlossaryEntry, query: string, language: Language): boolean {
  const wanted = fold(query.trim(), language);
  const texts = [entry.id, ...entry.variants, entry.preferred, entry.reason, ...(entry.exceptions ?? [])];
  return !wanted || texts.some((text) => fold(text, language).includes(wanted));
}

const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

function only(value: Record<string, unknown>, known: string[], place: string) {
  const extra = Object.keys(value).find((name) => !known.includes(name));
  if (extra !== undefined) throw new Error(`${place} has the unknown field “${extra}”.`);
}

/**
 * Reads the document that the glossary API accepts. Only its structure is checked here. Wrong terms
 * open in the editor, where each one is shown at its entry.
 */
export function parse(text: string): GlossaryFile {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    throw new Error("The file is not valid JSON.");
  }
  if (!record(value)) throw new Error("The file must hold one glossary object.");
  only(value, ["glossary_id", "language", "entries"], "The file");
  const { glossary_id, language, entries } = value;
  if (typeof glossary_id !== "string") throw new Error("The file needs the text field “glossary_id”.");
  if (language !== "tr" && language !== "en") throw new Error("“language” must be “tr” or “en”.");
  if (!Array.isArray(entries)) throw new Error("The file needs the list “entries”.");
  if (entries.length > MAX_ENTRIES) throw new Error(`The file has ${entries.length} entries. At most ${MAX_ENTRIES} are allowed.`);
  return {
    glossary_id,
    language,
    entries: entries.map((entry: unknown, index) => {
      if (!record(entry)) throw new Error(`Entry ${index + 1} is not an object.`);
      const place = `Entry ${index + 1}${typeof entry.id === "string" ? ` (${entry.id})` : ""}`;
      only(entry, ["id", "variants", "preferred", "reason", "exceptions"], place);
      const string = (name: string) => {
        const field = entry[name];
        if (typeof field !== "string") throw new Error(`${place} needs the text field “${name}”.`);
        // An input field would drop a line break without a word.
        if (/[\r\n]/.test(field)) throw new Error(`${place} has a line break in “${name}”.`);
        return field;
      };
      const list = (name: string, field: unknown) => {
        if (!Array.isArray(field) || !field.every((term) => typeof term === "string" && term.trim() && !/[\r\n]/.test(term))) {
          throw new Error(`${place} needs a list of single-line terms in “${name}”.`);
        }
        return field as string[];
      };
      return {
        id: string("id"),
        variants: list("variants", entry.variants),
        preferred: string("preferred"),
        reason: string("reason"),
        exceptions: entry.exceptions === undefined ? [] : list("exceptions", entry.exceptions),
      };
    }),
  };
}
