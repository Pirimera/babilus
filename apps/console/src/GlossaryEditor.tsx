import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
  Input,
  RadioGroup,
  RadioGroupItem,
  SearchInput,
  Textarea,
} from "@publikit/ui";
import { useMutation } from "@tanstack/react-query";
import { Check, Pencil, Plus, Save, Trash2, Undo2 } from "lucide-react";
import { memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { createGlossaryDraft, type GlossaryEntry, type GlossaryVersion, type Language, type Session } from "./api";
import { explain, FormError } from "./auth-form";
import {
  addRow,
  changed,
  matches,
  MAX_ENTRIES,
  problems,
  toEntry,
  toFile,
  type Draft,
  type Problem,
  type Row,
  type RowField,
} from "./terms";
import { Ask } from "./Ask";

const SAVE: Record<string, string> = {
  INVALID_REQUEST: "The gateway refused this draft, although this page found no error in it. Nothing was saved.",
  GLOSSARY_STORE_UNAVAILABLE: "The glossary store is unavailable. Nothing was saved. Your changes are still here.",
  UNAUTHORIZED: "Your session has ended. Nothing was saved. Sign in again on this page to continue with your changes.",
};
const LANGUAGES: [Language, string][] = [
  ["tr", "Turkish"],
  ["en", "English"],
];
const NONE: Problem[] = [];

export function Editor({
  tenant,
  place,
  draft,
  session,
  onChange,
  onSaved,
  onDiscard,
}: {
  tenant: string;
  /** The workspace as people see it. */
  place: string;
  draft: Draft;
  session: Session;
  onChange: (change: (draft: Draft) => Draft) => void;
  onSaved: (version: GlossaryVersion) => void;
  onDiscard: () => void;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set());
  // Empty fields of a new entry are no error yet. They are after an attempt to save, and in a file.
  const [tried, setTried] = useState(draft.source !== null && !draft.fixed);
  const [removed, setRemoved] = useState<{ row: Row; index: number }>();
  const [asking, setAsking] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const focus = useRef<string[]>([]);
  const found = useMemo(() => problems(draft.rows, draft.language), [draft.rows, draft.language]);
  const save = useMutation({
    mutationFn: () => createGlossaryDraft(tenant, toFile(draft), session.csrf_token),
    onSuccess: onSaved,
  });

  // Rows appear and disappear under the keyboard focus, so each action names its next place.
  useEffect(() => {
    const wanted = focus.current;
    focus.current = [];
    for (const selector of wanted) {
      const element = root.current?.querySelector<HTMLElement>(selector);
      if (element) return element.focus();
    }
  });
  useEffect(() => root.current?.querySelector<HTMLElement>("h3")?.focus(), []);

  const show = useCallback((key: number, on: boolean) => {
    const row = `[data-entry="${key}"]`;
    focus.current = on ? [`${row} [aria-invalid="true"]`, `${row} textarea`] : [`${row} [data-edit]`];
    setOpen((all) => {
      const next = new Set(all);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });
  }, []);
  const edit = useCallback(
    (key: number, field: RowField, value: string) =>
      onChange((all) => ({ ...all, rows: all.rows.map((row) => (row.key === key ? { ...row, [field]: value } : row)) })),
    [onChange],
  );
  const rows = useRef(draft.rows);
  rows.current = draft.rows;
  const remove = useCallback(
    (key: number) => {
      const index = rows.current.findIndex((row) => row.key === key);
      setRemoved({ row: rows.current[index]!, index });
      focus.current = ["[data-undo]"];
      onChange((all) => ({ ...all, rows: all.rows.filter((row) => row.key !== key) }));
    },
    [onChange],
  );

  function add() {
    const next = addRow(draft);
    onChange(() => next);
    show(next.rows[0]!.key, true);
  }

  function undo() {
    if (!removed) return;
    onChange((all) => ({ ...all, rows: [...all.rows.slice(0, removed.index), removed.row, ...all.rows.slice(removed.index)] }));
    focus.current = [`[data-entry="${removed.row.key}"] [data-edit]`];
    setRemoved(undefined);
  }

  const visible = draft.rows.filter((row) => open.has(row.key) || matches(toEntry(row), query, draft.language));
  const idError = !/^[A-Za-z0-9_-]{1,48}$/.test(draft.glossary_id.trim());
  const listed = draft.rows.flatMap((row) => {
    const blocks = (found.get(row.key) ?? NONE).filter((problem) => tried || !problem.empty).map((problem) => problem.blocks);
    return blocks.length ? [{ row, blocks }] : [];
  });
  const invalid = idError || [...found.values()].some((list) => list.some((problem) => problem.blocks === "save"));
  const count = draft.rows.length;
  const dirty = changed(draft);

  function submit() {
    setTried(true);
    if (!invalid && count > 0 && count <= MAX_ENTRIES) return save.mutate();
    const first = draft.rows.find((row) => found.get(row.key)?.some((problem) => problem.blocks === "save"));
    if (idError) focus.current = ["[data-glossary-id]"];
    else if (first) show(first.key, true);
  }

  return (
    <div ref={root} className="grid min-w-0 gap-6">
      <Card>
        <CardHeader>
          <CardTitle tabIndex={-1} className="wrap-anywhere outline-none">
            {draft.source ? `Draft from ${draft.source}` : "New glossary"}
          </CardTitle>
          <CardDescription>
            For {place}. Nothing is stored until you save. A saved draft gets the next version number, is not used in any
            run and never changes. Save again for the next number.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          {draft.fixed ? (
            <p className="wrap-anywhere text-sm">
              Glossary: <strong>{draft.glossary_id}</strong>
            </p>
          ) : (
            <Field invalid={idError && (tried || draft.glossary_id !== "")}>
              <FieldLabel>Glossary ID</FieldLabel>
              <Input
                data-glossary-id
                autoComplete="off"
                spellCheck={false}
                value={draft.glossary_id}
                disabled={save.isPending}
                onChange={(event) => {
                  const glossary_id = event.target.value;
                  onChange((all) => ({ ...all, glossary_id }));
                }}
              />
              <FieldDescription>For example yayin-tr. With an ID that already exists you add a version to it.</FieldDescription>
              <FieldError match={idError && (tried || draft.glossary_id !== "")}>
                Use 1 to 48 letters without accents, digits, - or _.
              </FieldError>
            </Field>
          )}
          <div className="grid gap-2">
            <h4 id="glossary-language" className="text-sm font-medium">
              Language of the texts
            </h4>
            <RadioGroup
              aria-labelledby="glossary-language"
              className="flex flex-wrap gap-6"
              value={draft.language}
              disabled={save.isPending}
              onValueChange={(next) => onChange((all) => ({ ...all, language: next as Language }))}
            >
              {LANGUAGES.map(([value, label]) => (
                <Field key={value} className="grid-cols-[auto_1fr] items-center gap-x-2">
                  <RadioGroupItem value={value} className="border-muted-foreground" />
                  <FieldLabel>{label}</FieldLabel>
                </Field>
              ))}
            </RadioGroup>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Entries</CardTitle>
          <CardDescription>
            {count} of at most {MAX_ENTRIES}. Findings name an entry by its ID, so keep the ID when you change an entry.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid min-w-0 gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <SearchInput
              className="min-w-48 flex-1"
              value={query}
              onValueChange={setQuery}
              labels={{ placeholder: "Search entries" }}
            />
            <Button variant="outline" disabled={count >= MAX_ENTRIES || save.isPending} onClick={add}>
              <Plus aria-hidden /> Add entry
            </Button>
          </div>
          {listed.length > 0 && <Problems listed={listed} onShow={(key) => show(key, true)} />}
          {removed && (
            <div role="status" className="flex flex-wrap items-center gap-3 rounded-md border p-3 text-sm">
              <span className="wrap-anywhere">{removed.row.id || "The entry"} was removed from this draft.</span>
              <Button data-undo variant="outline" size="sm" disabled={count >= MAX_ENTRIES || save.isPending} onClick={undo}>
                <Undo2 aria-hidden /> Undo
              </Button>
            </div>
          )}
          <p role="status" className="text-sm text-muted-foreground">
            {count === 0 && "No entries yet. A draft needs at least one."}
            {count > 0 && query.trim() && `${visible.length} of ${count} entries shown.`}
          </p>
          <ul aria-label="Entries" className="grid min-w-0">
            {visible.map((row) => (
              <EntryRow
                key={row.key}
                row={row}
                open={open.has(row.key)}
                language={draft.language}
                disabled={save.isPending}
                problems={(found.get(row.key) ?? NONE).filter((problem) => tried || !problem.empty)}
                onShow={show}
                onEdit={edit}
                onRemove={remove}
              />
            ))}
          </ul>
        </CardContent>
      </Card>

      <div className="sticky bottom-0 z-10 grid gap-3 border-t bg-background py-3">
        {save.isError && <FormError>{explain(save.error, SAVE)}</FormError>}
        {asking ? (
          <Ask
            title="Discard your changes?"
            action="Discard changes"
            destructive
            onAction={onDiscard}
            onCancel={() => setAsking(false)}
          >
            This draft is not saved. Discarding it cannot be undone.
          </Ask>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <Button disabled={save.isPending || !dirty || count === 0} onClick={submit}>
              <Save aria-hidden /> {save.isPending ? "Saving…" : "Save draft"}
            </Button>
            <Button variant="outline" disabled={save.isPending} onClick={() => (dirty ? setAsking(true) : onDiscard())}>
              {dirty ? "Discard" : "Close"}
            </Button>
            <p role="status" className="text-sm text-muted-foreground">
              {dirty ? "Unsaved changes" : "No changes yet"}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

function Problems({
  listed,
  onShow,
}: {
  listed: { row: Row; blocks: Problem["blocks"][] }[];
  onShow: (key: number) => void;
}) {
  const wrong = listed.filter(({ blocks }) => blocks.includes("save"));
  const clashing = listed.filter(({ blocks }) => !blocks.includes("save"));
  const groups = [
    { list: wrong, title: "must be corrected before you can save" },
    { list: clashing, title: "conflict with another entry. You can save this draft, but not publish it" },
  ];
  return (
    <div role="group" aria-label="Entries with problems" className="grid gap-3 rounded-md border border-destructive/50 p-3 text-sm">
      {groups.map(
        ({ list, title }) =>
          list.length > 0 && (
            <div key={title} className="grid gap-2">
              <p>
                {list.length} {list.length === 1 ? "entry" : "entries"}: {title}.
              </p>
              <div className="flex max-h-32 flex-wrap gap-2 overflow-y-auto p-1">
                {list.map(({ row }, index) => (
                  <Button key={row.key} variant="outline" size="sm" onClick={() => onShow(row.key)}>
                    {row.id.trim() || `Entry ${index + 1} without ID`}
                  </Button>
                ))}
              </div>
            </div>
          ),
      )}
    </div>
  );
}

type EntryRowProps = {
  row: Row;
  open: boolean;
  language: Language;
  disabled: boolean;
  problems: Problem[];
  onShow: (key: number, on: boolean) => void;
  onEdit: (key: number, field: RowField, value: string) => void;
  onRemove: (key: number) => void;
};

const INPUTS: { field: RowField; label: string; hint?: string; many?: boolean }[] = [
  { field: "variants", label: "Unwanted forms", hint: "One per line. Upper and lower case do not matter.", many: true },
  { field: "preferred", label: "Preferred form" },
  { field: "reason", label: "Reason", hint: "Editors see it with each finding." },
  {
    field: "exceptions",
    label: "Exceptions (optional)",
    hint: "One per line. Names and phrases that stay unchanged, with their exact upper and lower case.",
    many: true,
  },
  { field: "id", label: "Entry ID" },
];

/** Hundreds of rows stay on the page, so typing in one must not render the others again. */
const EntryRow = memo(
  function EntryRow({ row, open, language, disabled, problems: list, onShow, onEdit, onRemove }: EntryRowProps) {
    const name = row.id.trim() || "entry without ID";
    const buttons = (
      <Button variant="outline" size="sm" aria-label={`Remove ${name}`} disabled={disabled} onClick={() => onRemove(row.key)}>
        <Trash2 aria-hidden /> Remove
      </Button>
    );
    if (!open) {
      return (
        <EntryItem entry={toEntry(row)} language={language} rowKey={row.key} problems={list}>
          <Button data-edit variant="outline" size="sm" aria-label={`Edit ${name}`} disabled={disabled} onClick={() => onShow(row.key, true)}>
            <Pencil aria-hidden /> Edit
          </Button>
          {buttons}
        </EntryItem>
      );
    }
    return (
      <li data-entry={row.key} className="scroll-mb-24 border-t py-4">
        <div role="group" aria-label={`Edit ${name}`} className="grid gap-4 rounded-md border p-3 sm:grid-cols-2">
          {INPUTS.map(({ field, label, hint, many }) => {
            const own = list.filter((problem) => problem.field === field).map((problem) => problem.message);
            const Control = many ? Textarea : Input;
            return (
              <Field key={field} invalid={own.length > 0} className="content-start">
                <FieldLabel>{label}</FieldLabel>
                <Control
                  lang={field === "id" ? undefined : language}
                  autoComplete="off"
                  spellCheck={field !== "id"}
                  className="scroll-mb-32"
                  value={row[field]}
                  disabled={disabled}
                  onChange={(event: { target: { value: string } }) => onEdit(row.key, field, event.target.value)}
                />
                {hint && <FieldDescription>{hint}</FieldDescription>}
                <FieldError match={own.length > 0}>{own.join(" ")}</FieldError>
              </Field>
            );
          })}
          <div className="flex flex-wrap items-end gap-2">
            <Button variant="outline" size="sm" aria-label={`Close ${name}`} onClick={() => onShow(row.key, false)}>
              <Check aria-hidden /> Done
            </Button>
            {buttons}
          </div>
        </div>
      </li>
    );
  },
  (before, after) =>
    before.row === after.row &&
    before.open === after.open &&
    before.language === after.language &&
    before.disabled === after.disabled &&
    before.onEdit === after.onEdit &&
    before.onRemove === after.onRemove &&
    before.problems.length === after.problems.length &&
    before.problems.every((problem, index) => problem.message === after.problems[index]!.message),
);

/** One entry to read, with its problems. `children` are its buttons. */
export function EntryItem({
  entry,
  language,
  rowKey,
  problems: list = NONE,
  children,
}: {
  entry: GlossaryEntry;
  language: Language;
  rowKey?: number;
  problems?: Problem[];
  children?: ReactNode;
}) {
  const exceptions = entry.exceptions ?? [];
  return (
    <li data-entry={rowKey} className="flex min-w-0 scroll-mb-24 flex-wrap items-start justify-between gap-3 border-t py-3">
      <div className="grid min-w-0 flex-1 basis-60 gap-1 text-sm">
        <p className="wrap-anywhere">
          <Badge variant="outline">{entry.id || "No ID"}</Badge>{" "}
          <span lang={language}>{entry.variants.join(", ") || "…"}</span> <span aria-hidden>→</span>
          <span className="sr-only">, preferred form</span>{" "}
          <strong lang={language} className="font-medium">
            {entry.preferred || "…"}
          </strong>
        </p>
        {entry.reason && (
          <p lang={language} className="wrap-anywhere text-muted-foreground">
            {entry.reason}
          </p>
        )}
        {exceptions.length > 0 && (
          <p className="wrap-anywhere text-muted-foreground">
            Exceptions: <span lang={language}>{exceptions.join(", ")}</span>
          </p>
        )}
        {list.map((problem) => (
          <p key={problem.message} className="wrap-anywhere font-medium text-destructive">
            {problem.message}
          </p>
        ))}
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </li>
  );
}
