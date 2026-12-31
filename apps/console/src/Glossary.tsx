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
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@publikit/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Pencil, Play, Plus, Search, Upload } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";

import {
  activateGlossary,
  checkGlossary,
  getGlossaries,
  getGlossaryVersion,
  getTenants,
  PLAYGROUND,
  publishGlossary,
  type GlossaryOverview,
  type GlossarySummary,
  type GlossaryVersion,
  type Session,
} from "./api";
import { Ask } from "./Ask";
import { explain, FormError } from "./auth-form";
import { points } from "./findings";
import {
  changed,
  CONFLICTS,
  difference,
  emptyDraft,
  FIELDS,
  matches,
  MAX_FILE,
  MAX_SAMPLE,
  parse,
  problems,
  shown,
  toDraft,
  toRow,
  type Change,
  type Draft,
} from "./terms";
import { Editor, EntryItem } from "./GlossaryEditor";
import { Marked, words } from "./Results";
import { person, when } from "./runs";

const FIRST = 10;

/** Kept outside this page, so an expired session does not discard it. */
export type Unsaved = { user: string; tenant: string; draft: Draft; changed: boolean };

const FAILED: Record<string, string> = {
  GLOSSARY_CONFLICT: "Entries contradict each other, so this version cannot be published.",
  GLOSSARY_NOT_FOUND: "This version does not exist in this workspace.",
  GLOSSARY_NOT_PUBLISHED: "This version is not published yet. The active version has not changed.",
  GLOSSARY_STORE_UNAVAILABLE: "The glossary store is unavailable right now. Nothing has changed.",
  INVALID_REQUEST: "The gateway refused this text.",
  ROLE_FORBIDDEN: "Your role does not allow this.",
  TENANT_NOT_SYNCED: "This workspace no longer exists on this site.",
  UNAUTHORIZED: "Your session has ended. Sign in again.",
};

const placeName = (tenant: string) => (tenant === PLAYGROUND ? "the Evaluate page" : `workspace ${tenant}`);
const entries = (count: number) => `${count} ${count === 1 ? "entry" : "entries"}`;
const LANGUAGE = { tr: "Turkish", en: "English" };

export function Glossary({ session, unsaved }: { session: Session; unsaved: RefObject<Unsaved | undefined> }) {
  const kept = unsaved.current?.user === session.user.id ? unsaved.current : undefined;
  const client = useQueryClient();
  const [picked, setPicked] = useState(kept?.tenant);
  const [draft, setDraft] = useState(kept?.draft);
  const [restored, setRestored] = useState(Boolean(kept?.changed));
  const [open, setOpen] = useState<string>();
  const [notice, setNotice] = useState("");
  // Stays while someone corrects a draft and tries the next version on the same text.
  const [sample, setSample] = useState("");
  const edits = session.user.role !== "viewer";
  const tenants = useQuery({ queryKey: ["glossary", "tenants"], queryFn: ({ signal }) => getTenants(signal), retry: false });
  const choices = [...(tenants.data ?? []), PLAYGROUND];
  const tenant = picked ?? (tenants.data?.length === 1 ? tenants.data[0] : undefined);
  const overview = useQuery({
    queryKey: ["glossary", "versions", tenant],
    queryFn: ({ signal }) => getGlossaries(tenant!, signal),
    enabled: tenant !== undefined,
    retry: false,
  });

  useEffect(() => {
    unsaved.current =
      draft && tenant ? { user: session.user.id, tenant, draft, changed: changed(draft) } : undefined;
  }, [draft, tenant, session.user.id, unsaved]);

  const change = useCallback((next: (draft: Draft) => Draft) => setDraft((all) => all && next(all)), []);

  function begin(next: Draft) {
    setNotice("");
    setRestored(false);
    // The workspace must not change under a draft, not even when the list of workspaces does.
    setPicked(tenant);
    setDraft(next);
  }

  function end() {
    setDraft(undefined);
    setRestored(false);
  }

  const editing = draft !== undefined && tenant !== undefined && edits;
  return (
    <>
      <div className="grid gap-1">
        <h2 className="text-lg font-semibold">Glossary</h2>
        <p className="text-sm text-muted-foreground">
          The terms a workspace wants and does not want in its texts. Capabilities with a terminology check use the active
          version. The gateway finds the terms itself and never sends the glossary to a model.
        </p>
      </div>
      {restored && <p role="status">Your unsaved changes from before you signed in again are still here.</p>}
      {draft && !edits && (
        <FormError>Your role no longer allows changes. An unsaved draft is kept until you close this page.</FormError>
      )}

      <Field>
        <FieldLabel>Workspace</FieldLabel>
        <Select
          value={tenant ?? null}
          disabled={editing}
          onValueChange={(next) => {
            setPicked(String(next));
            setOpen(undefined);
            setNotice("");
          }}
        >
          <SelectTrigger className="max-w-md">
            <SelectValue placeholder="Choose a workspace" />
          </SelectTrigger>
          <SelectContent>
            {choices.map((name) => (
              <SelectItem key={name} value={name}>
                {name === PLAYGROUND ? "Evaluate page of this console" : name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {editing && <FieldDescription>Save or discard the draft to choose another workspace.</FieldDescription>}
      </Field>
      {tenants.isError && <FormError>The workspaces could not be loaded. {explain(tenants.error, FAILED)}</FormError>}

      {editing ? (
        <Editor
          tenant={tenant}
          place={placeName(tenant)}
          draft={draft}
          session={session}
          onChange={change}
          onDiscard={end}
          onSaved={(version) => {
            end();
            client.setQueryData(["glossary", "version", tenant, version.glossary], version);
            void client.invalidateQueries({ queryKey: ["glossary", "versions", tenant] });
            setOpen(version.glossary);
            setNotice(`Saved as ${version.glossary}. It is a draft and not in use.`);
          }}
        />
      ) : (
        tenant && (
          <>
            {overview.isPending && <p role="status">Loading the versions…</p>}
            {overview.isError && <FormError>The versions could not be loaded. {explain(overview.error, FAILED)}</FormError>}
            {overview.data && (
              <Versions key={tenant} overview={overview.data} open={open} edits={edits} onOpen={setOpen} onDraft={begin} />
            )}
            <p role="status" className="text-sm font-medium empty:hidden">
              {notice}
            </p>
            {overview.data && open && edits && (
              <Version
                key={`${tenant}/${open}`}
                tenant={tenant}
                reference={open}
                overview={overview.data}
                session={session}
                onDraft={begin}
                onNotice={setNotice}
                sample={sample}
                onSample={setSample}
              />
            )}
          </>
        )
      )}
    </>
  );
}

function Versions({
  overview,
  open,
  edits,
  onOpen,
  onDraft,
}: {
  overview: GlossaryOverview;
  open?: string;
  edits: boolean;
  onOpen: (reference: string) => void;
  onDraft: (draft: Draft) => void;
}) {
  const file = useRef<HTMLInputElement>(null);
  const [problem, setProblem] = useState<string>();
  const [all, setAll] = useState(false);
  const { versions, active, required } = overview;
  const listed = all ? versions : versions.filter((item, index) => index < FIRST || item.glossary === active);

  async function load(chosen: File) {
    try {
      if (chosen.size > MAX_FILE) throw new Error("The file is larger than one megabyte.");
      onDraft(toDraft(parse(await chosen.text()), chosen.name, false));
    } catch (error) {
      setProblem(`${chosen.name} was not imported. ${(error as Error).message}`);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Versions</CardTitle>
        <CardDescription>
          {active ? `Active: ${active}.` : "No version is active."}{" "}
          {required
            ? "A run stops when no active glossary fits the language of its text."
            : "A run without a fitting active glossary continues without the terminology check."}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid min-w-0 gap-4">
        {edits ? (
          <div className="flex flex-wrap gap-3">
            <Button variant="outline" onClick={() => onDraft(emptyDraft())}>
              <Plus aria-hidden /> New glossary
            </Button>
            <Button variant="outline" onClick={() => file.current?.click()}>
              <Upload aria-hidden /> Import JSON file
            </Button>
            <input
              ref={file}
              type="file"
              accept=".json,application/json"
              aria-label="Glossary file"
              className="hidden"
              onChange={(event) => {
                const chosen = event.target.files?.[0];
                // The same file can be chosen again after a correction.
                setProblem(undefined);
                if (chosen) void load(chosen);
                event.target.value = "";
              }}
            />
          </div>
        ) : (
          <p className="text-sm">Your role shows the list of versions. An operator can read and edit the entries.</p>
        )}
        {problem && <FormError>{problem}</FormError>}
        {versions.length === 0 && <p>This workspace has no glossary yet.</p>}
        <ul aria-label="Versions" className="grid min-w-0">
          {listed.map((item) => (
            <VersionRow
              key={item.glossary}
              item={item}
              active={item.glossary === active}
              current={item.glossary === open}
              onOpen={edits ? onOpen : undefined}
            />
          ))}
        </ul>
        {listed.length < versions.length && (
          <Button variant="outline" className="justify-self-start" onClick={() => setAll(true)}>
            Show all {versions.length} versions
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

const published = (item: GlossarySummary) =>
  `Published ${when(item.published_at!)} ${
    item.published_by?.startsWith("user:") ? `by ${person(item.published_by)}` : `without a console account${item.published_by ? ` (${item.published_by})` : ""}`
  }`;

function VersionRow({
  item,
  active,
  current,
  onOpen,
}: {
  item: GlossarySummary;
  active: boolean;
  current: boolean;
  onOpen?: (reference: string) => void;
}) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 border-t py-3">
      <div className="grid min-w-0 flex-1 basis-60 gap-1 text-sm">
        <p className="flex flex-wrap items-center gap-2 wrap-anywhere font-medium">
          {item.glossary}
          {active && <Badge>Active</Badge>}
          <Badge variant="outline">{item.status === "draft" ? "Draft" : "Published"}</Badge>
        </p>
        <p className="wrap-anywhere text-muted-foreground">
          {LANGUAGE[item.language]}, {entries(item.entry_count)}.{" "}
          {item.published_at ? published(item) : `Saved ${when(item.created_at)}`}.
        </p>
      </div>
      {onOpen && (
        <Button
          variant="outline"
          size="sm"
          aria-label={`Open ${item.glossary}`}
          aria-pressed={current}
          onClick={() => onOpen(item.glossary)}
        >
          {current ? "Opened" : "Open"}
        </Button>
      )}
    </li>
  );
}

const useVersion = (tenant: string, reference: string | null) =>
  useQuery({
    queryKey: ["glossary", "version", tenant, reference],
    queryFn: ({ signal }) => getGlossaryVersion(tenant, reference!, signal),
    enabled: reference !== null,
    retry: false,
  });

function save(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  // Some browsers start the download after this function.
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

function Version({
  tenant,
  reference,
  overview,
  session,
  onDraft,
  onNotice,
  sample,
  onSample,
}: {
  tenant: string;
  reference: string;
  overview: GlossaryOverview;
  session: Session;
  onDraft: (draft: Draft) => void;
  onNotice: (text: string) => void;
  sample: string;
  onSample: (text: string) => void;
}) {
  const client = useQueryClient();
  const heading = useRef<HTMLHeadingElement>(null);
  const [query, setQuery] = useState("");
  const [asking, setAsking] = useState<"publish" | "activate">();
  const [required, setRequired] = useState<boolean>();
  const version = useVersion(tenant, reference);
  const active = reference === overview.active;
  const admin = session.user.role === "admin";
  const data = version.data;
  const file = data && {
    glossary_id: reference.slice(0, reference.lastIndexOf("@")),
    language: data.language,
    entries: data.entries,
  };
  const found = useMemo(() => (data ? problems(data.entries.map(toRow), data.language) : undefined), [data]);

  useEffect(() => heading.current?.focus(), []);

  const refresh = () => client.invalidateQueries({ queryKey: ["glossary", "versions", tenant] });
  const publish = useMutation({
    mutationFn: () => publishGlossary(tenant, reference, session.csrf_token),
    onSuccess: async (next) => {
      client.setQueryData(["glossary", "version", tenant, reference], next);
      setAsking(undefined);
      onNotice(`${reference} is published. It is not active yet.`);
      await refresh();
    },
  });
  const activate = useMutation({
    mutationFn: () =>
      activateGlossary(tenant, { glossary: reference, required: required ?? overview.required }, session.csrf_token),
    onSuccess: (next) => {
      client.setQueryData(["glossary", "versions", tenant], next);
      setAsking(undefined);
      onNotice(`${reference} is active for ${placeName(tenant)}.`);
    },
  });

  function ask(what: "publish" | "activate") {
    publish.reset();
    activate.reset();
    onNotice("");
    setRequired(undefined);
    setAsking(what);
    // Someone else may have activated another version since this page was loaded.
    void refresh();
  }

  const visible = data?.entries.map((entry, index) => ({ entry, index })).filter(({ entry }) => matches(entry, query, data.language)) ?? [];
  const error = publish.error ?? activate.error;
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle ref={heading} tabIndex={-1} className="flex flex-wrap items-center gap-2 wrap-anywhere outline-none">
            {reference}
            {active && <Badge>Active</Badge>}
            {data && <Badge variant="outline">{data.status === "draft" ? "Draft" : "Published"}</Badge>}
          </CardTitle>
          <CardDescription>
            {data?.status === "published"
              ? "A published version never changes. Start a draft from it to change an entry."
              : "A saved draft never changes. Continue in a new draft to change an entry."}
          </CardDescription>
        </CardHeader>
        <CardContent className="grid min-w-0 gap-4">
          {version.isPending && <p role="status">Loading the entries…</p>}
          {version.isError && <FormError>The entries could not be loaded. {explain(version.error, FAILED)}</FormError>}
          {data && file && (
            <>
              {data.conflicts.length > 0 && (
                <FormError>
                  This draft cannot be published, because entries contradict each other.
                  <ul className="list-disc ps-5">
                    {data.conflicts.map(({ entry_ids: [first, second], reason }) => (
                      <li key={`${first} ${second} ${reason}`} className="wrap-anywhere">
                        {first} and {second}: {CONFLICTS[reason]}.
                      </li>
                    ))}
                  </ul>
                </FormError>
              )}
              <div className="flex flex-wrap gap-3">
                <Button variant="outline" onClick={() => onDraft(toDraft(file, reference, true))}>
                  <Pencil aria-hidden /> Edit in a new draft
                </Button>
                <Button variant="outline" onClick={() => save(`${reference}.json`, `${JSON.stringify(file, null, 2)}\n`)}>
                  <Download aria-hidden /> Export JSON file
                </Button>
                {admin && !asking && data.status === "draft" && (
                  <Button disabled={data.conflicts.length > 0} onClick={() => ask("publish")}>
                    Publish…
                  </Button>
                )}
                {admin && !asking && data.status === "published" && (
                  <Button onClick={() => ask("activate")}>
                    <Play aria-hidden /> {active ? "Glossary requirement…" : "Activate…"}
                  </Button>
                )}
              </div>
              {!admin && !active && (
                <p className="text-sm text-muted-foreground">An admin can publish and activate versions.</p>
              )}
              {asking && (
                <Compared
                  tenant={tenant}
                  version={data}
                  overview={overview}
                  render={(comparison, ready) => (
                    <Ask
                      title={asking === "publish" ? `Publish ${reference}?` : `Use ${reference} for ${placeName(tenant)}?`}
                      action={asking === "publish" ? `Publish ${reference}` : active ? "Save requirement" : `Activate ${reference}`}
                      pending={publish.isPending || activate.isPending}
                      blocked={!ready || (asking === "activate" && active && (required ?? overview.required) === overview.required)}
                      onAction={() => (asking === "publish" ? publish : activate).mutate()}
                      onCancel={() => setAsking(undefined)}
                    >
                      <p>
                        {asking === "publish"
                          ? "Publishing cannot be undone. It does not change any run. You activate the version in a separate step."
                          : "New runs and newly accepted jobs use this version at once. Jobs that are already accepted keep theirs. You can activate an earlier version again at any time."}
                      </p>
                      {asking === "activate" && (
                        <label className="flex items-start gap-2">
                          <input type="checkbox" checked={required ?? overview.required} disabled={activate.isPending}
                            onChange={(event) => setRequired(event.target.checked)} />
                          Require a matching glossary. Stop runs when no active glossary fits the language of the text.
                        </label>
                      )}
                      {comparison}
                      {error && <FormError>{explain(error, FAILED)}</FormError>}
                    </Ask>
                  )}
                />
              )}
            </>
          )}
        </CardContent>
      </Card>
      {data && <Try tenant={tenant} version={data} csrf={session.csrf_token} text={sample} onText={onSample} />}
      {data && (
        <Card>
          <CardHeader>
            <CardTitle>Entries</CardTitle>
          </CardHeader>
          <CardContent className="grid min-w-0 gap-3">
            <SearchInput value={query} onValueChange={setQuery} labels={{ placeholder: "Search entries" }} />
            <p role="status" className="text-sm text-muted-foreground">
              {query.trim() ? `${visible.length} of ${entries(data.entries.length)} shown.` : `${entries(data.entries.length)}.`}
            </p>
            <ul aria-label="Entries" className="grid min-w-0">
              {visible.map(({ entry, index }) => (
                <EntryItem
                  key={entry.id}
                  entry={entry}
                  language={data.language}
                  problems={data.status === "draft" ? found?.get(index) : undefined}
                />
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
    </>
  );
}

const KIND = { added: "New", removed: "Removed", changed: "Changed" };

/** Loads the active version and hands the changes to `render`. */
function Compared({
  tenant,
  version,
  overview,
  render,
}: {
  tenant: string;
  version: GlossaryVersion;
  overview: GlossaryOverview;
  render: (comparison: ReactNode, ready: boolean) => ReactNode;
}) {
  const current = useVersion(tenant, overview.active);
  if (overview.active === null) {
    return render(<p>No version is active now, so there is nothing to compare with. This version has {entries(version.entries.length)}.</p>, true);
  }
  if (current.isError) {
    return render(<FormError>The active version could not be loaded, so nothing is compared. {explain(current.error, FAILED)}</FormError>, false);
  }
  if (!current.data) return render(<p role="status">Comparing with {overview.active}…</p>, false);
  const changes = difference(current.data.entries, version.entries);
  const count = (kind: Change["kind"]) => changes.filter((change) => change.kind === kind).length;
  const other = current.data.glossary.split("@")[0] !== version.glossary.split("@")[0];
  return render(
    <>
      <p className="font-medium">
        Compared with the active {overview.active}: {count("added")} new, {count("changed")} changed, {count("removed")} removed.
      </p>
      {other && <p>The active version belongs to another glossary. Entries with the same ID are compared.</p>}
      {current.data.language !== version.language && (
        <p>
          The language changes from {LANGUAGE[current.data.language]} to {LANGUAGE[version.language]}. Texts in the old
          language are then no longer checked.
        </p>
      )}
      {changes.length > 0 && (
        <ul aria-label="Changes" tabIndex={0} className="grid max-h-96 min-w-0 overflow-y-auto rounded-sm focus-visible:outline-2 focus-visible:outline-ring">
          {changes.map((change) => (
            <ChangeItem key={`${change.kind} ${change.id}`} change={change} />
          ))}
        </ul>
      )}
    </>,
    true,
  );
}

function ChangeItem({ change: { id, kind, before, after } }: { change: Change }) {
  const entry = (after ?? before)!;
  return (
    <li className="grid min-w-0 gap-1 border-t py-2">
      <p className="wrap-anywhere">
        <Badge variant="outline">{KIND[kind]}</Badge> {id}
        {kind !== "changed" && `: ${shown(entry, "variants")} → ${entry.preferred}`}
      </p>
      {kind === "changed" &&
        FIELDS.filter(([field]) => shown(before!, field) !== shown(after!, field)).map(([field, label]) => (
          <p key={field} className="wrap-anywhere text-muted-foreground">
            {label}: before “{shown(before!, field) || "none"}”, now “{shown(after!, field) || "none"}”
          </p>
        ))}
    </li>
  );
}

function Try({
  tenant,
  version,
  csrf,
  text,
  onText,
}: {
  tenant: string;
  version: GlossaryVersion;
  csrf: string;
  text: string;
  onText: (text: string) => void;
}) {
  const check = useMutation({
    mutationFn: async (sample: string) => ({ sample, ...(await checkGlossary(tenant, version.glossary, sample, csrf)) }),
  });
  const size = points(text).length;
  const result = check.data;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Try it</CardTitle>
        <CardDescription>
          See what {version.glossary} finds in a short text. This runs only the term check, calls no model and does not store
          the text.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid min-w-0 gap-4">
        <Field invalid={size > MAX_SAMPLE}>
          <FieldLabel>Text to check</FieldLabel>
          <Textarea
            lang={version.language}
            autoComplete="off"
            className="min-h-24"
            value={text}
            onChange={(event) => {
              onText(event.target.value);
              // A result describes one text only.
              check.reset();
            }}
          />
          <FieldDescription>
            {size} of {MAX_SAMPLE} characters
          </FieldDescription>
          <FieldError match={size > MAX_SAMPLE}>Use at most {MAX_SAMPLE} characters.</FieldError>
        </Field>
        <Button
          variant="outline"
          className="justify-self-start"
          disabled={!text.trim() || size > MAX_SAMPLE || check.isPending}
          onClick={() => check.mutate(text)}
        >
          <Search aria-hidden /> Check the text
        </Button>
        {check.isError && <FormError>{explain(check.error, FAILED)}</FormError>}
        <p role="status" className="text-sm font-medium empty:hidden">
          {result &&
            (result.findings.length === 0
              ? `${version.glossary} finds none of its terms in this text.`
              : `${result.findings.length} ${result.findings.length === 1 ? "term" : "terms"} found with ${version.glossary}.`)}
          {result?.status === "limit_reached" && " The list is incomplete, because the text has too many of them."}
        </p>
        {result && result.findings.length > 0 && (
          <>
            <Marked name="Marked text" field="body" text={result.sample} lang={version.language} findings={result.findings} />
            <ol aria-label="Found terms" className="grid min-w-0 gap-3 text-sm">
              {result.findings.map((finding, index) => (
                <li key={index} className="grid gap-1 border-t pt-3">
                  <p className="wrap-anywhere">
                    <Badge variant="outline">{index + 1}</Badge>{" "}
                    <strong lang={version.language} className="font-medium">
                      “{finding.spans[0]?.text}”
                    </strong>{" "}
                    {finding.source}
                  </p>
                  <p className="wrap-anywhere">
                    {finding.replacement !== null ? (
                      <>
                        Suggested: <span lang={version.language}>{finding.replacement}</span>
                      </>
                    ) : (
                      `No suggestion, an editor has to decide: ${words(finding.review_reason ?? "")}.`
                    )}
                  </p>
                  <p lang={version.language} className="wrap-anywhere text-muted-foreground">
                    {finding.reason}
                  </p>
                </li>
              ))}
            </ol>
          </>
        )}
      </CardContent>
    </Card>
  );
}
