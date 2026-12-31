import { Button, Input, Textarea } from "@publikit/ui";
import { useState } from "react";
import type { Session } from "./api";
import { explain, FormError } from "./auth-form";
import {
  admin,
  Choice,
  Code,
  DetailsArea,
  DocumentField,
  Empty,
  Filter,
  Inspect,
  List,
  Panel,
  params,
  Readout,
  Refresh,
  Status,
  json,
  parseObject,
  send,
  useAction,
  useData,
} from "./controls";

type Props = { session: Session };
type Route = {
  primary?: Slot;
  fallback?: Slot;
  enabled?: boolean;
  pipeline?: Record<string, string> | string[];
  quality_override?: string;
  model?: string;
  default_max_ms?: number;
};
type Routes = {
  revision: string;
  device_profile: string;
  sync_tasks: Record<string, Route>;
  async_tasks: Record<string, Route>;
  device_models: object;
  cloud_providers?: string[];
  model_defaults: object;
};
type Instruction = {
  instruction?: string;
  tone?: string;
  style?: string;
  locale_overrides?: Record<string, string | null>;
};
type Prompts = {
  revision: string;
  text_label: string;
  supported_locales: string[];
  tasks: Record<string, Instruction>;
};
type Voice = { id?: string; name: string; locale: string; description?: string | null };
type Voices = { revision: string; supported_locales: string[]; profiles: Voice[] };
const routing = admin + "routing/catalog",
  prompts = admin + "prompts/catalog",
  voices = admin + "voice/catalog";

export function Effective({ kind, task, workspace }: { kind: "routing" | "prompts"; task: string; workspace?: string }) {
  const [filter, set] = useState("");
  const data = useData<{ blocked_reasons?: string[]; prompt_preview?: string }>(
    admin + kind + "/effective?" + filter,
    undefined,
    !!filter,
  );
  return (
    <Panel title={kind === "routing" ? "Effective route" : "Effective prompt"}>
      <form
        className="actions preview-filters"
        onChange={() => set("")}
        onSubmit={(e) => {
          e.preventDefault();
          const next = params(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>);
          if (next === filter) void data.refetch();
          else set(next);
        }}
      >
        <label>Task<Input required name="task" placeholder="Task or capability" defaultValue={task} /></label>
        {workspace ? <input type="hidden" name="tenant_id" value={workspace} /> :
          <label>Optional workspace<Input name="tenant_id" placeholder="Workspace ID" /></label>}
        {kind === "prompts" && <label>Locale<Input className="max-w-28" name="locale" defaultValue="en" minLength={2} /></label>}
        <Button type="submit" variant="outline">
          Preview saved settings
        </Button>
      </form>
      {filter && (
        <Readout query={data}>
          {(v) => (
            <>
              <span className="subtle">{[...new URLSearchParams(filter).values()].join(" · ")}</span>
              {v.blocked_reasons?.length ? <p>{v.blocked_reasons.join(", ")}</p> : null}
              {v.prompt_preview ? (
                <>
                  <Code value={v.prompt_preview} />
                  <Inspect value={v} label="Prompt layers" />
                </>
              ) : (
                <Code value={v} />
              )}
            </>
          )}
        </Readout>
      )}
    </Panel>
  );
}

type Slot = { tier: "cloud" | "local"; provider?: string; model: string };
function routeKeys(route: Route, asyncTask: boolean) {
  const fields = ["primary", "fallback", "default_max_ms"];
  if (!Array.isArray(route.pipeline)) fields.push("pipeline");
  if (asyncTask) fields.push("model", "quality_override");
  return fields;
}
function editableRoute(route: Route, asyncTask: boolean) {
  const allowed = routeKeys(route, asyncTask);
  return Object.fromEntries(Object.entries(route).filter(([name, v]) => allowed.includes(name) && v != null));
}

// GET includes read-only fields like endpoint, priority, stream and worker.
// Only send changed, writable fields for the selected task.
function changes(draft: Record<string, unknown> | null, route: Route, asyncTask: boolean) {
  if (!draft || route.enabled === false) return null;
  const previous = editableRoute(route, asyncTask);
  const allowed = routeKeys(route, asyncTask);
  if (Object.keys(draft).some((k) => !allowed.includes(k))) return null;
  for (const k of ["primary", "fallback"]) {
    const slot = draft[k] as Slot | undefined;
    if (
      slot != null &&
      (!["cloud", "local"].includes(slot.tier) ||
        typeof slot.model !== "string" ||
        !slot.model.trim() ||
        (slot.tier === "cloud" && !slot.provider))
    )
      return null;
  }
  if (
    draft.default_max_ms != null &&
    (!Number.isSafeInteger(draft.default_max_ms) || Number(draft.default_max_ms) <= 0)
  )
    return null;
  return Object.fromEntries(Object.entries(draft).filter(([name, v]) => json(v) !== json(previous[name])));
}
function RouteForm({
  value,
  edit,
  cloud,
  asyncTask,
}: {
  value: Record<string, unknown>;
  edit: (v: string) => void;
  cloud: string[];
  asyncTask: boolean;
}) {
  const update = (k: string, v: unknown) => edit(json({ ...value, [k]: v }));
  return (
    <>
      {(["primary", "fallback"] as const).map((k) => {
        const slot = value[k] as Slot | undefined;
        const label = k === "primary" ? "Primary" : "Fallback";
        return (
          <div className="form-grid" key={k}>
            <label>
              {label} tier
              <Choice
                label={label + " tier"}
                value={typeof slot?.tier === "string" ? slot.tier : "None"}
                values={["None", "local", "cloud"]}
                onChange={(tier) => update(k, tier === "None" ? null : { tier, model: "" })}
              />
            </label>
            {slot?.tier === "cloud" && (
              <label>
                {label} provider
                <Choice
                  label={label + " provider"}
                  values={cloud}
                  value={typeof slot.provider === "string" ? slot.provider : ""}
                  onChange={(provider) => update(k, { ...slot, provider, model: "" })}
                />
              </label>
            )}
            {slot && (
              <label>
                {label} model
                <Input
                  value={typeof slot.model === "string" ? slot.model : ""}
                  onChange={(e) => update(k, { ...slot, model: e.target.value })}
                />
              </label>
            )}
          </div>
        );
      })}
      <div className="form-grid">
        <label>
          Timeout in milliseconds
          <Input
            type="number"
            min={1}
            value={typeof value.default_max_ms === "number" ? String(value.default_max_ms) : ""}
            onChange={(e) => update("default_max_ms", e.target.value ? Number(e.target.value) : null)}
          />
        </label>
        {asyncTask &&
          (["model", "quality_override"] as const).map((k) => (
            <label key={k}>
              {k === "model" ? "Job model" : "Quality override"}
              <Input
                value={typeof value[k] === "string" ? value[k] : ""}
                onChange={(e) => update(k, e.target.value || null)}
              />
            </label>
          ))}
      </div>
    </>
  );
}
function RouteFields({ session, data, refresh }: Props & { data: Routes; refresh: () => void }) {
  const [key, pick] = useState("");
  const [term, set] = useState("");
  const [draft, edit] = useState("");
  const save = useAction(session, refresh);
  const items = (["sync_tasks", "async_tasks"] as const).flatMap((group) =>
    Object.entries(data[group]).map(([name, route]) => ({ group, name, route, key: group + "/" + name })),
  );
  const selected = items.find((i) => i.key === key);
  const initial = selected ? json(editableRoute(selected.route, selected.group === "async_tasks")) : "";
  const modified = draft !== initial;
  const value = parseObject(draft);
  const patch = selected ? changes(value, selected.route, selected.group === "async_tasks") : null;
  const editable = session.user.role === "admin";
  return (
    <>
      <Panel
        title={"Task routes · " + data.device_profile}
        action={<Filter label="Find task" value={term} set={set} />}
      >
        <List
          label="Task routes"
          columns={["Task", "Mode", "Primary", "Fallback", "Timeout (ms)", "Settings"]}
          rows={items
            .filter((i) =>
              [i.name, i.route.primary?.model, i.route.model, i.route.fallback?.model, i.route.primary?.provider]
                .join(" ").toLowerCase().includes(term.trim().toLowerCase()),
            )
            .map((i) => ({
              id: i.key,
              cells: [
                i.name,
                i.group.split("_")[0],
                i.route.primary?.model ?? i.route.model,
                i.route.fallback?.model,
                i.route.default_max_ms,
                <Button
                  size="sm"
                  variant="outline"
                  aria-pressed={i.key === key}
                  disabled={modified || save.busy}
                  onClick={() => {
                    pick(i.key);
                    edit(json(editableRoute(i.route, i.group === "async_tasks")));
                  }}
                >
                  {editable && i.route.enabled !== false ? "Edit" : "Inspect"}
                </Button>,
              ],
            }))}
        />
        {modified && <p className="subtle" role="status">Save or discard this draft before selecting another route.</p>}
        <Inspect
          label="Device and model defaults"
          value={{ device: data.device_models, defaults: data.model_defaults }}
        />
      </Panel>
      {selected && (
        <DetailsArea key={key}>
          <Panel title={selected.name}>
            {editable && selected.route.enabled !== false ? (
              <>
                <p className="subtle">
                  Only this task is patched. Omitted fields keep their values. Use null to clear a field.
                </p>
                <fieldset disabled={save.busy} className="grid min-w-0 gap-4">
                  {value && (
                    <RouteForm
                      value={value}
                      edit={edit}
                      cloud={data.cloud_providers ?? []}
                      asyncTask={selected.group === "async_tasks"}
                    />
                  )}
                  <details className="inspect">
                    <summary>Advanced route and pipeline</summary>
                    <DocumentField label="Route settings" value={draft} set={edit} />
                  </details>
                </fieldset>
                <Inspect label="Current task definition" value={selected.route} />
                {!patch && (
                  <FormError>
                    Use valid route fields, a positive timeout and a model for each enabled tier. Cloud routes also
                    require a provider.
                  </FormError>
                )}
                <div className="actions">
                  <Button
                    className="justify-self-start"
                    disabled={!patch || !data.revision || save.busy || !Object.keys(patch).length}
                    onClick={() =>
                      save.ask({
                        path: routing,
                        method: "PUT",
                        body: { revision: data.revision, [selected.group]: { [selected.name]: patch } },
                        title: "Save route for " + selected.name + "?",
                        action: "Update routing",
                        note: <Code value={patch} />,
                      })
                    }
                  >
                    Save route
                  </Button>
                  <Button variant="outline" disabled={!modified || save.busy} onClick={() => edit(initial)}>
                    Discard changes
                  </Button>
                </div>
                {save.confirm}
              </>
            ) : (
              <Code value={selected.route} />
            )}
          </Panel>
        </DetailsArea>
      )}
      <Effective kind="routing" key={key} task={selected?.name ?? items[0]?.name ?? ""} />
    </>
  );
}

export function Routing({ session }: Props) {
  const data = useData<Routes>(routing);
  return (
    <>
      <div className="view-head">
        <h2>Routing</h2>
        <Refresh query={data} />
      </div>
      <Readout query={data}>
        {(v) => <RouteFields session={session} data={v} key={v.revision} refresh={() => void data.refetch()} />}
      </Readout>
    </>
  );
}

function PromptEditor({ session, data, refresh }: Props & { data: Prompts; refresh: () => void }) {
  const keys = Object.keys(data.tasks);
  const [task, set] = useState(keys[0] ?? "");
  const [draft, edit] = useState<Instruction>(data.tasks[task] ?? {});
  const [label, rename] = useState(data.text_label);
  const save = useAction(session, refresh);
  const writable = session.user.role === "admin";
  const body = {
    revision: data.revision,
    text_label: label || null,
    tasks: {
      [task]: {
        instruction: draft.instruction || null,
        style: draft.style || null,
        tone: draft.tone || null,
        locale_overrides: draft.locale_overrides,
      },
    },
  };
  const changed = label !== data.text_label || json(draft) !== json(data.tasks[task]);
  return (
    <>
      <Panel
        title="Prompt library"
        action={
          <Choice
            label="Prompt task"
            value={task}
            values={keys}
            disabled={save.busy || changed}
            onChange={(name) => {
              set(name);
              edit(data.tasks[name]);
            }}
          />
        }
      >
        <fieldset disabled={!writable || save.busy} className="grid min-w-0 gap-4">
          <label>
            Default instruction
            <Textarea
              value={draft.instruction ?? ""}
              rows={5}
              onChange={(e) => edit({ ...draft, instruction: e.target.value })}
            />
          </label>
          <div className="form-grid">
            <label>
              Style
              <Input value={draft.style ?? ""} onChange={(e) => edit({ ...draft, style: e.target.value })} />
            </label>
            <label>
              Tone
              <Input value={draft.tone ?? ""} onChange={(e) => edit({ ...draft, tone: e.target.value })} />
            </label>
            <label>
              Platform text label
              <Input value={label} onChange={(e) => rename(e.target.value)} />
            </label>
          </div>
          <div className="form-grid">
            {data.supported_locales.map((locale) => (
              <label key={locale}>
                Override · {locale}
                <Textarea
                  rows={5}
                  value={draft.locale_overrides?.[locale] ?? ""}
                  placeholder="Use default instruction"
                  onChange={(e) =>
                    edit({
                      ...draft,
                      locale_overrides: { ...draft.locale_overrides, [locale]: e.target.value || null },
                    })
                  }
                />
              </label>
            ))}
          </div>
        </fieldset>
        {writable && (
          <div className="actions">
            <Button
              disabled={!task || !changed || save.busy || !data.revision}
              onClick={() =>
                save.ask({
                  path: prompts,
                  method: "PUT",
                  body,
                  title: "Update " + task + "?",
                  action: "Update prompt",
                  note: (
                    <>
                      <p>The text label applies across the platform. Blank overrides fall back to the default.</p>
                      <Code value={body} />
                    </>
                  ),
                })
              }
            >
              Save prompt
            </Button>
            <Button
              disabled={save.busy || !changed}
              variant="outline"
              onClick={() => {
                edit(data.tasks[task]);
                rename(data.text_label);
              }}
            >
              Discard changes
            </Button>
          </div>
        )}
        {save.confirm}
      </Panel>
      <Effective key={task} kind="prompts" task={task} />
    </>
  );
}
export function PromptLibrary({ session }: Props) {
  const data = useData<Prompts>(prompts);
  return (
    <>
      <div className="view-head">
        <h2>Prompts</h2>
        <Refresh query={data} />
      </div>
      <Readout query={data}>
        {(v) => <PromptEditor session={session} data={v} key={v.revision} refresh={() => void data.refetch()} />}
      </Readout>
    </>
  );
}

function Profiles({ session, data, refresh }: Props & { data: Voices; refresh: () => void }) {
  const [items, set] = useState(data.profiles);
  const save = useAction(session, refresh);
  const writable = session.user.role === "admin";
  const changed = json(items) !== json(data.profiles);
  function update(index: number, row: Voice) {
    set(items.map((v, i) => (i === index ? row : v)));
  }
  return (
    <Panel
      title="Platform voice profiles"
      action={
        writable && (
          <Button
            variant="outline"
            size="sm"
            disabled={save.busy}
            onClick={() => set([...items, { name: "", locale: data.supported_locales?.[0] ?? "tr" }])}
          >
            Add voice
          </Button>
        )
      }
    >
      {items.length === 0 && <Empty>No platform profiles.</Empty>}
      {items.map((v, i) => (
        <fieldset key={v.id ?? i} disabled={save.busy || !writable} className="form-grid">
          <label>
            Name
            <Input value={v.name} onChange={(e) => update(i, { ...v, name: e.target.value })} />
          </label>
          <label>
            Locale
            <Choice
              label={"Locale " + (i + 1)}
              value={v.locale}
              values={data.supported_locales ?? ["tr", "en", "ar"]}
              disabled={save.busy || !writable}
              onChange={(locale) => update(i, { ...v, locale })}
            />
          </label>
          <label>
            Description
            <Input
              value={v.description ?? ""}
              onChange={(e) => update(i, { ...v, description: e.target.value || null })}
            />
          </label>
          {writable && (
            <Button variant="outline" className="self-end" onClick={() => set(items.filter((_, j) => i !== j))}>
              Remove
            </Button>
          )}
        </fieldset>
      ))}
      {writable && (
        <div className="actions">
          <Button
            disabled={!data.revision || !changed || save.busy || items.some((v) => !v.name.trim())}
            onClick={() =>
              save.ask({
                path: voices,
                method: "PUT",
                body: { revision: data.revision, profiles: items },
                title: "Replace platform voice profiles?",
                action: "Save profiles",
                note: (
                  <>
                    <p>
                      Replaces {data.profiles.length} profiles with {items.length}.
                    </p>
                    <Code value={items} />
                  </>
                ),
              })
            }
          >
            Save profiles
          </Button>
          <Button disabled={!changed || save.busy} variant="outline" onClick={() => set(data.profiles)}>
            Discard changes
          </Button>
        </div>
      )}
      {save.confirm}
    </Panel>
  );
}
export function VoiceCatalog({ session }: Props) {
  const data = useData<Voices>(voices);
  return (
    <>
      <div className="view-head">
        <h2>Voices</h2>
        <Refresh query={data} />
      </div>
      <Readout query={data}>
        {(v) => <Profiles key={v.revision} session={session} data={v} refresh={() => void data.refetch()} />}
      </Readout>
    </>
  );
}

type Result = { output?: string; source?: string; status?: string; routing?: object; usage?: object };
export function Playground({ session }: Props) {
  const [task, select] = useState("rewrite");
  const [locale, change] = useState("tr");
  const [text, edit] = useState("");
  const [url, set] = useState("");
  const [tasks, choose] = useState(["labels"]);
  const [busy, run] = useState(false);
  const [error, fail] = useState("");
  const [result, show] = useState<Result>();
  const vision = task === "analyze";
  return (
    <>
      <div className="view-head">
        <div>
          <h2>Playground</h2>
          <p className="subtle">Use approved samples only. Runs use platform routing and can reach cloud providers.</p>
        </div>
      </div>
      <div className="overview-grid">
        <Panel title="Input">
          <form
            className="grid gap-4"
            onChange={() => {
              show(undefined);
              fail("");
            }}
            onSubmit={async (e) => {
              e.preventDefault();
              run(true);
              fail("");
              show(undefined);
              const fields = new FormData(e.currentTarget);
              const options = Object.fromEntries(
                ["tone", "style", "max_tokens"]
                  .filter((k) => fields.get(k))
                  .map((k) => [k, k === "max_tokens" ? Number(fields.get(k)) : fields.get(k)]),
              );
              const body = vision ? { locale, tasks, image_url: url.trim() } : { locale, input: text, options };
              try {
                show(
                  await send<Result>(session, {
                    path: admin + "playground/" + (vision ? "vision/analyze" : "text/" + task),
                    method: "POST",
                    body,
                  }),
                );
              } catch (err) {
                fail(explain(err as Error));
              } finally {
                run(false);
              }
            }}
          >
            <div className="actions">
              <Choice
                label="Task"
                disabled={busy}
                value={task}
                values={["rewrite", "summarize", "translate", "generate", "analyze"]}
                onChange={(t) => {
                  select(t);
                  show(undefined);
                  fail("");
                }}
              />
              <Choice
                label="Language"
                disabled={busy}
                value={locale}
                values={["tr", "en", "ar"]}
                onChange={(v) => {
                  change(v);
                  show(undefined);
                  fail("");
                }}
              />
            </div>
            {vision ? (
              <>
                <Input
                  aria-label="Image URL"
                  type="url"
                  required
                  placeholder="Public image URL"
                  value={url}
                  disabled={busy}
                  onChange={(e) => set(e.target.value)}
                />
                <div className="actions">
                  {["labels", "text", "moderation", "faces"].map((k) => (
                    <label key={k}>
                      <input
                        type="checkbox"
                        checked={tasks.includes(k)}
                        disabled={busy}
                        onChange={(e) => choose(e.target.checked ? [...tasks, k] : tasks.filter((t) => t !== k))}
                      />{" "}
                      {k}
                    </label>
                  ))}
                </div>
              </>
            ) : (
              <>
                <Textarea
                  rows={9}
                  aria-label="Sample text"
                  placeholder="Enter sample text"
                  required
                  disabled={busy}
                  value={text}
                  onChange={(e) => edit(e.target.value)}
                />
                <details className="inspect">
                  <summary>Generation options</summary>
                  <div className="form-grid">
                    <label>
                      Tone
                      <Input name="tone" disabled={busy} />
                    </label>
                    <label>
                      Style
                      <Input name="style" disabled={busy} />
                    </label>
                    <label>
                      Max tokens
                      <Input type="number" name="max_tokens" min={1} disabled={busy} />
                    </label>
                  </div>
                </details>
              </>
            )}
            <Button type="submit" disabled={busy || (vision ? !tasks.length || !url.trim() : !text.trim())}>
              {busy ? "Running…" : "Run task"}
            </Button>
            {error && <FormError>{error}</FormError>}
          </form>
        </Panel>
        <Panel title="Result" action={result && <Status value={result.source ?? result.status ?? "completed"} />}>
          {result ? (
            <>
              <Code value={result.output ?? result} />
              {result.output != null && (
                <Inspect label="Routing and usage" value={{ routing: result.routing, usage: result.usage }} />
              )}
            </>
          ) : (
            <Empty>{busy ? "Waiting for a response…" : "Run a task to see its output."}</Empty>
          )}
        </Panel>
      </div>
    </>
  );
}
