import { Button, Field, FieldLabel, Input, PasswordInput } from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, PLAYGROUND, request, type Session, type User } from "./api";
import { CodeField, explain, FormError } from "./auth-form";
import {
  admin,
  Choice,
  Code,
  DetailsArea,
  DocumentField,
  Filter,
  List,
  Panel,
  Readout,
  Refresh,
  Status,
  json,
  params,
  parseObject,
  segment,
  send,
  useAction,
  useData,
} from "./controls";
import { number } from "./Overview";
import { Effective } from "./Configuration";

type Props = { session: Session };
type Tenant = { tenant_id: string; display_name?: string; enabled?: boolean; status?: string };
type Usage = { tenant_id: string; date: string; request_count: number; gpu_seconds: number; cloud_tokens: number };
type Policy = Tenant & { auth?: unknown; features?: Record<string, boolean>; quota?: { daily_requests?: number } };
const flags = [
  "text",
  "vision",
  "ocr",
  "faces",
  "image_gen",
  "training_feedback",
  "tts",
  "transform",
  "video_keyframe",
  "mcp.incoming",
  "mcp.outgoing",
  "capability.run",
  "capability.outcomes",
  "capability.evidence.quote@1.0.0",
  "capability.text.summarize@1.0.0",
  "capability.legal.clauses@0.1.0",
  "capability.publishing.proofread@0.1.0",
  "capability.publishing.proofread@0.2.0",
  "capability.publishing.brief@0.1.0",
  "agent.publishing.review@0.1.0",
];
const fixed = ["tenant_id", "status", "auth", "display_name", "enabled", "features", "quota"];
function PolicyEditor({
  session,
  policy,
  match,
  path,
  refresh,
}: Props & {
  policy: Policy;
  match?: string;
  path: string;
  refresh: () => void;
}) {
  const { tenant_id, auth, features = {}, quota = {}, status, enabled, display_name, ...other } = policy;
  const [name, rename] = useState(display_name ?? "");
  const [active, toggle] = useState(enabled ?? false);
  const [limit, setLimit] = useState(String(quota.daily_requests ?? 0));
  const [grants, setGrants] = useState(features);
  const [advanced, edit] = useState(json(other));
  const [task, choose] = useState("");
  const [validation, setValidation] = useState<unknown>();
  const extra = parseObject(advanced);
  const save = useAction(session, refresh);
  const check = useAction(session, () => {}, setValidation);
  const valid = !!extra && !fixed.some((k) => k in extra) && !!limit.trim() && Number.isSafeInteger(Number(limit));
  const body = {
    ...extra,
    tenant_id,
    auth,
    display_name: name.trim() || null,
    enabled: active,
    features: grants,
    quota: { ...quota, daily_requests: Number(limit) },
  };
  const busy = save.busy || check.busy;
  // A new draft can be left open for a long time. Recheck before the first sync.
  async function verifyNew() {
    const current = await (await request("GET", path)).json();
    if (current.tenant_id !== tenant_id || current.status !== "not_synced")
      throw new ApiError(412, "POLICY_REVISION_CONFLICT", "Reload this workspace.");
  }
  return (
    <>
      <fieldset disabled={busy} className="grid min-w-0 gap-4" onChange={() => setValidation(undefined)}>
        <div className="form-grid">
          <label>
            Display name
            <Input value={name} onChange={(e) => rename(e.target.value)} />
          </label>
          <label>
            Daily requests · 0 for unlimited
            <Input type="number" value={limit} onChange={(e) => setLimit(e.target.value)} />
          </label>
        </div>
        <label>
          <input type="checkbox" checked={active} onChange={(e) => toggle(e.target.checked)} /> Workspace enabled
        </label>
        <p className="subtle">
          Default preserves the platform rule. Versioned capabilities need explicit permission. Each app also needs its
          own grant.
        </p>
        <div className="grant-grid">
          {Array.from(new Set([...flags, ...Object.keys(features)])).map((k) => (
            <div key={k}>
              <span>{k}</span>
              <Choice
                label={k}
                disabled={busy}
                value={grants[k] == null ? "Default" : grants[k] ? "Allow" : "Deny"}
                values={["Default", "Allow", "Deny"]}
                onChange={(v) => {
                  const next = { ...grants };
                  if (v === "Default") delete next[k];
                  else next[k] = v === "Allow";
                  setGrants(next);
                  setValidation(undefined);
                }}
              />
            </div>
          ))}
        </div>
        <details className="inspect">
          <summary>Routing, cloud, prompts and other overrides</summary>
          <DocumentField label="Advanced policy" value={advanced} set={edit} />
        </details>
        {!valid && (
          <FormError>
            Use a whole number for the quota and a JSON object for overrides. Leave identity, credentials, grants and
            quota out of the overrides.
          </FormError>
        )}
        <p className="subtle">
          Check routing for the whole policy, or specify an exact versioned key such as
          capability.publishing.brief@0.1.0.
        </p>
        <div className="actions">
          <Input
            aria-label="Task to validate"
            placeholder="Capability key (optional)"
            value={task}
            onChange={(e) => choose(e.target.value)}
          />
          <Button
            variant="outline"
            disabled={!valid}
            onClick={() =>
              check.ask({
                path: admin + "routing/validate" + (task.trim() ? "?" + params({ task: task.trim() }) : ""),
                method: "POST",
                body,
                title: "Validate routing for " + tenant_id + "?",
                note: task.trim()
                  ? "Checks the draft for " + task + " without saving."
                  : "Checks the routing policy without saving.",
                action: "Validate",
              })
            }
          >
            Check routing
          </Button>
          <Button
            disabled={!valid}
            onClick={() =>
              save.ask({
                path,
                match,
                method: "PUT",
                body,
                beforeSend: status === "not_synced" ? verifyNew : undefined,
                title: "Save policy for " + tenant_id + "?",
                note: (
                  <>
                    <p>
                      {active ? "Enable" : "Disable"} this workspace. This affects all its applications and queued jobs.
                      Review the settings below.
                    </p>
                    <Code value={{ ...body, auth: undefined }} />
                  </>
                ),
                action: "Confirm policy",
                destructive: !active,
              })
            }
          >
            {status === "not_synced" ? "Create workspace" : "Save policy"}
          </Button>
        </div>
      </fieldset>
      {check.confirm}
      {validation != null && <Code value={validation} />}
      {save.confirm}
    </>
  );
}
function PolicyPanel({ session, id, refresh }: Props & { id: string; refresh: () => void }) {
  const path = admin + "tenants/" + segment(id) + "/policy";
  const policy = useQuery({
    queryKey: ["console", path],
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
    queryFn: async ({ signal }) => {
      const response = await request("GET", path, { signal });
      const policy: Policy = await response.json();
      return { policy, match: response.headers.get("ETag") ?? undefined };
    },
  });
  return (
    <Panel title={"Policy · " + id} action={<Refresh query={policy} label="Reload policy" />}>
      <Readout query={policy}>
        {({ policy: data, match }) =>
          data.tenant_id !== id || (data.status !== "not_synced" && !/^"[1-9]\d*"$/.test(match ?? "")) ? (
            <FormError>Cannot verify this workspace and revision. Saving is disabled.</FormError>
          ) : (
            <PolicyEditor
              key={String(policy.dataUpdatedAt)}
              session={session}
              policy={data}
              match={match}
              path={path}
              refresh={() => {
                void policy.refetch();
                refresh();
              }}
            />
          )
        }
      </Readout>
    </Panel>
  );
}

function UsagePanel({ id }: { id: string }) {
  const usage = useData<Usage>(admin + "usage?" + params({ tenant_id: id }));
  return (
    <Panel title={"Usage · " + id} action={<Refresh query={usage} />}>
      <Readout query={usage}>
        {(v) =>
          v.tenant_id === id ? (
            <div className="facts">
              <div>
                <span>Date</span>
                {v.date}
              </div>
              <div>
                <span>Requests</span>
                {number(v.request_count)}
              </div>
              <div>
                <span>GPU seconds</span>
                {number(v.gpu_seconds)}
              </div>
              <div>
                <span>Cloud tokens</span>
                {number(v.cloud_tokens)}
              </div>
            </div>
          ) : (
            <FormError>Unexpected workspace.</FormError>
          )
        }
      </Readout>
    </Panel>
  );
}

export function Workspaces({ session }: Props) {
  const list = useData<{ tenants: Tenant[] }>(admin + "tenants");
  const editable = session.user.role === "admin";
  const [term, set] = useState("");
  const [id, select] = useState("");
  const [draft, change] = useState("");
  return (
    <>
      <div className="view-head">
        <h2>Workspaces</h2>
        <Refresh query={list} />
      </div>
      <Panel title="Workspace directory" action={<Filter label="Find workspace" value={term} set={set} />}>
        <Readout query={list}>
          {({ tenants }) => (
            <List
              label="Workspaces"
              columns={["Workspace", "ID", "State", "Manage"]}
              rows={tenants
                .filter(
                  (t) =>
                    t.tenant_id !== PLAYGROUND &&
                    [t.display_name, t.tenant_id, t.status, t.enabled ? "enabled" : "disabled"]
                      .join(" ").toLowerCase().includes(term.trim().toLowerCase()),
                )
                .map((t) => ({
                  id: t.tenant_id,
                  cells: [
                    t.display_name,
                    t.tenant_id,
                    <Status value={t.status === "not_synced" ? t.status : t.enabled ? "enabled" : "disabled"} />,
                    <Button
                      size="sm"
                      variant="outline"
                      aria-pressed={t.tenant_id === id}
                      onClick={() => select(t.tenant_id)}
                    >
                      {editable ? "Usage & policy" : "View usage"}
                    </Button>,
                  ],
                }))}
            />
          )}
        </Readout>
        {editable && (
          <form
            className="actions"
            onSubmit={(e) => {
              e.preventDefault();
              if (draft && draft !== PLAYGROUND) select(draft);
            }}
          >
            <Input
              name="workspace"
              placeholder="New workspace ID"
              aria-label="New workspace ID"
              value={draft}
              onChange={(e) => change(e.target.value)}
              required
              pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]*"
            />
            <Button type="submit" variant="outline" disabled={!draft || draft === PLAYGROUND}>
              Check ID
            </Button>
            {draft === PLAYGROUND && <FormError>This ID is reserved for the playground.</FormError>}
          </form>
        )}
      </Panel>
      {id && (
        <DetailsArea key={id}>
          {list.data?.tenants.some((t) => t.tenant_id === id) && (
            <>
              <UsagePanel id={id} />
              <Effective key={id} kind="routing" task="" workspace={id} />
            </>
          )}
          {editable && <PolicyPanel key={id} session={session} id={id} refresh={() => void list.refetch()} />}
        </DetailsArea>
      )}
    </>
  );
}

type RecordUser = User & { status: string; last_sign_in_at: string | null };
type Setup = { user: RecordUser; setup_token: string; expires_at: string };
const roles = ["viewer", "operator", "admin"];
export function Users({ session }: Props) {
  const base = "/v1/console/users";
  const list = useData<{ users: RecordUser[] }>(base);
  const [role, choose] = useState("viewer");
  const [name, set] = useState("");
  const [issued, show] = useState<Setup>();
  const [query, search] = useState("");
  const change = useAction(
    session,
    () => void list.refetch(),
    (data) => {
      const result = data as Setup | undefined;
      if (result?.setup_token) {
        show(result);
        set("");
      }
    },
  );
  const locked = !!issued || change.busy;
  return (
    <>
      <div className="view-head">
        <h2>Console users</h2>
        <Refresh query={list} />
      </div>
      <Panel title="Invite a user">
        <form
          className="actions"
          onSubmit={(e) => {
            e.preventDefault();
            change.ask({
              method: "POST",
              path: base,
              body: { username: name, role },
              title: "Invite " + name + "?",
              action: "Create user",
              note: "The new " + role + " will receive access after password and authenticator setup.",
            });
          }}
        >
          <Input
            aria-label="Username"
            placeholder="Username"
            required
            disabled={locked}
            value={name}
            pattern="[a-z0-9][a-z0-9._\-]{2,63}"
            onChange={(e) => set(e.target.value)}
          />
          <Choice label="Invite role" disabled={locked} value={role} values={roles} onChange={choose} />
          <Button type="submit" disabled={locked}>
            Create setup link
          </Button>
        </form>
        {issued && (
          <>
            <p role="status">
              Share privately with {issued.user.username}. This link is shown once and expires{" "}
              {new Date(issued.expires_at).toLocaleString()}.
            </p>
            <Input
              autoComplete="off"
              readOnly
              aria-label="One-time setup link"
              value={window.location.origin + "/#setup=" + issued.setup_token}
              onFocus={(e) => e.target.select()}
            />
            <Button className="justify-self-start" onClick={() => show(undefined)}>
              Hide setup link
            </Button>
          </>
        )}
        {change.confirm}
      </Panel>
      <Panel title="People and roles" action={<Filter label="Find user, role or status" value={query} set={search} />}>
        <Readout query={list}>
          {({ users }) => (
            <List
              label="Console users"
              columns={["Username", "Role", "Status", "Last sign-in", "Actions"]}
              empty={query.trim() ? "No matching users." : "No users."}
              rows={users.filter((user) =>
                [user.username, user.role, user.status].join(" ").toLowerCase().includes(query.trim().toLowerCase()),
              ).map((user) => {
                const path = base + "/" + segment(user.id);
                const self = user.id === session.user.id;
                const disable = user.status !== "disabled";
                const name = user.username;
                return {
                  id: user.id,
                  cells: [
                    name,
                    self ? (
                      user.role
                    ) : (
                      <Choice
                        label={"Role for " + name}
                        value={user.role}
                        disabled={locked}
                        values={roles}
                        onChange={(role) => {
                          if (user.role !== role)
                            change.ask({
                              method: "PATCH",
                              path,
                              body: { role },
                              title: "Change role for " + name + "?",
                              note: user.role + " → " + role,
                              action: "Apply role",
                            });
                        }}
                      />
                    ),
                    <Status value={user.status} />,
                    user.last_sign_in_at && new Date(user.last_sign_in_at).toLocaleString(),
                    self ? (
                      <a href="#account" className="sub-link">
                        My account
                      </a>
                    ) : (
                      <div className="actions">
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={locked}
                          onClick={() =>
                            change.ask({
                              path,
                              method: "PATCH",
                              body: { disabled: disable },
                              title: (disable ? "Disable " : "Enable ") + name + "?",
                              note: "This changes access to the Console.",
                              destructive: disable,
                              action: "Confirm access",
                            })
                          }
                        >
                          {disable ? "Disable" : "Enable"}
                        </Button>
                        {disable && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={locked}
                            onClick={() =>
                              change.ask({
                                path: path + "/reset",
                                method: "POST",
                                title: "Reset " + name + "?",
                                action: "Reset credentials",
                                destructive: true,
                                note: "Revokes existing credentials and issues a one-time setup link.",
                              })
                            }
                          >
                            Reset
                          </Button>
                        )}
                        {user.status === "active" && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={locked}
                            onClick={() =>
                              change.ask({
                                path: path + "/sessions",
                                method: "DELETE",
                                title: "End all sessions for " + name + "?",
                                action: "End sessions",
                                destructive: true,
                                note: "The user must sign in again on every device.",
                              })
                            }
                          >
                            Sign out all
                          </Button>
                        )}
                      </div>
                    ),
                  ],
                };
              })}
            />
          )}
        </Readout>
      </Panel>
    </>
  );
}

export function Account({ session }: Props) {
  const [code, enter] = useState("");
  const [busy, set] = useState(false);
  const [error, fail] = useState("");
  const [success, done] = useState(false);
  return (
    <>
      <h2>My account</h2>
      <div className="overview-grid">
        <Panel title="Change password">
          <form
            className="grid gap-4"
            onSubmit={async (e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const data = new FormData(form);
              fail("");
              done(false);
              if (data.get("new_password") !== data.get("confirm")) {
                fail("The passwords do not match.");
                return;
              }
              set(true);
              try {
                await send(session, {
                  path: "/v1/console/password",
                  method: "PUT",
                  body: {
                    current_password: data.get("current_password"),
                    new_password: data.get("new_password"),
                    code,
                  },
                });
                form.reset();
                done(true);
              } catch (error) {
                fail(
                  explain(error as Error, {
                    INVALID_CREDENTIALS: "Check the current password and authenticator code.",
                  }),
                );
              } finally {
                set(false);
                enter("");
              }
            }}
          >
            <Field>
              <FieldLabel>Current password</FieldLabel>
              <PasswordInput name="current_password" autoComplete="current-password" required />
            </Field>
            <Field>
              <FieldLabel>New password</FieldLabel>
              <PasswordInput name="new_password" autoComplete="new-password" required minLength={12} maxLength={256} />
            </Field>
            <Field>
              <FieldLabel>Confirm password</FieldLabel>
              <PasswordInput name="confirm" autoComplete="new-password" required />
            </Field>
            <CodeField
              description="Use a fresh code. Changing the password ends all other sessions."
              value={code}
              onChange={enter}
            />
            {error && <FormError>{error}</FormError>}
            {success && <p role="status">Password changed.</p>}
            <Button disabled={busy || code.length !== 6} type="submit">
              Change password
            </Button>
          </form>
        </Panel>
        <Panel title="Session">
          <div className="facts">
            <div>
              <span>Username</span>
              {session.user.username}
            </div>
            <div>
              <span>Role</span>
              {session.user.role}
            </div>
            <div>
              <span>Expires</span>
              {new Date(session.expires_at).toLocaleString()}
            </div>
          </div>
        </Panel>
      </div>
    </>
  );
}
