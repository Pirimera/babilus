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
  FieldLabel,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import { KeyRound, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import {
  changeAccess,
  getAccess,
  getTenants,
  PLAYGROUND,
  VERSIONS,
  type AccessChange,
  type AppAccess,
  type Issued,
  type Session,
} from "./api";
import { Filter, resultCount } from "./controls";
import { Ask } from "./Ask";
import { explain, FormError } from "./auth-form";
import { when } from "./runs";
import { WORKFLOW_PERMISSIONS } from "./workflow";

const ERRORS = {
  INVALID_REQUEST: "Check the name and permissions. Use exact task names, without groups or job aliases.",
  ROTATION_IN_PROGRESS: "Two keys are still valid. Wait for one to expire or revoke it before rotating again.",
  ACCESS_REVOKED: "This application has already been revoked.",
  TENANT_NOT_SYNCED: "The workspace is no longer available.",
  UNAUTHORIZED: "Your session has ended. Sign in again.",
};

export function Applications({ session }: { session: Session }) {
  const [picked, setPicked] = useState<string>();
  const [locked, setLocked] = useState(false);
  const tenants = useQuery({
    queryKey: ["applications", "tenants"],
    queryFn: ({ signal }) => getTenants(signal),
    retry: false,
    refetchOnWindowFocus: false,
  });
  const choices = tenants.data?.filter((name) => name !== PLAYGROUND) ?? [];
  const tenant = picked
    ? locked || choices.includes(picked) ? picked : undefined
    : choices.length === 1 ? choices[0] : undefined;
  return (
    <div className="grid gap-6">
      <div className="grid gap-1">
        <h2 className="text-lg font-semibold">Application access</h2>
        <p className="text-sm text-muted-foreground">
          Each application has its own keys and jobs. Workspace policy limits its permissions. All applications share
          the workspace quota.
        </p>
      </div>
      <Field>
        <FieldLabel>Workspace</FieldLabel>
        <Select value={tenant ?? null} disabled={locked || !choices.length} onValueChange={(value) => setPicked(String(value))}>
          <SelectTrigger className="max-w-md"><SelectValue placeholder="Choose a workspace" /></SelectTrigger>
          <SelectContent>
            {choices.map((name) => <SelectItem key={name} value={name}>{name}</SelectItem>)}
          </SelectContent>
        </Select>
      </Field>
      {tenants.isPending && <p role="status">Loading workspaces…</p>}
      {tenants.isError && (
        <FormError>
          {explain(tenants.error, ERRORS)}
          <Button variant="outline" disabled={tenants.isFetching} onClick={() => void tenants.refetch()}>Try again</Button>
        </FormError>
      )}
      {tenants.isSuccess && picked && !tenant && <FormError>Choose an available workspace.</FormError>}
      {tenants.isSuccess && !choices.length && <p>Sync a workspace policy first.</p>}
      {tenant && <Records key={tenant} tenant={tenant} csrf={session.csrf_token} lock={setLocked} />}
    </div>
  );
}

type Action =
  | { kind: "create" }
  | { kind: "edit" | "rotate" | "toggle" | "revoke"; record: AppAccess; secret?: string };

function Records({ tenant, csrf, lock }: { tenant: string; csrf: string; lock: (busy: boolean) => void }) {
  const records = useQuery({
    queryKey: ["applications", tenant, "access"],
    queryFn: ({ signal }) => getAccess(tenant, signal),
    retry: false,
    gcTime: 0,
  });
  const [action, setAction] = useState<Action>();
  const [pending, setPending] = useState(false);
  const [issued, setIssued] = useState<Issued>();
  const keyValue = useRef<HTMLElement>(null);
  useEffect(() => {
    if (issued) keyValue.current?.focus();
  }, [issued]);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();

  function choose(next?: Action) {
    setAction(next);
    setError(undefined);
    setNotice(undefined);
    lock(!!next);
  }

  // Issued keys live only in this component. A write is never retried or cached.
  async function save(change: AccessChange) {
    if (pending) return;
    setPending(true);
    setError(undefined);
    try {
      const result = await changeAccess(tenant, change, csrf);
      setAction(undefined);
      search("");
      if ("secret" in result) {
        setIssued(result);
      } else {
        lock(false);
        setNotice(`Updated access for ${result.name}.`);
      }
      await records.refetch();
    } catch (cause) {
      setError(explain(cause as Error, ERRORS));
      await records.refetch();
    } finally {
      setPending(false);
    }
  }

  const busy = pending || !!action || !!issued;
  const [term, search] = useState("");
  const visible = records.data?.filter((record) =>
    (action && action.kind !== "create" && action.record.access_id === record.access_id) ||
    [record.name, record.access_id, record.status, ...record.permissions]
      .join(" ").toLowerCase().includes(term.trim().toLowerCase()),
  );
  return (
    <div className="grid min-w-0 gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="wrap-anywhere font-semibold">Applications in {tenant}</h3>
        <Button disabled={busy || !records.isSuccess} onClick={() => choose({ kind: "create" })}>
          <Plus aria-hidden /> New application
        </Button>
      </div>
      {records.isPending && <p role="status">Loading applications…</p>}
      {records.isError && (
        <FormError>
          Access could not be refreshed. {explain(records.error, ERRORS)}
          <Button variant="outline" disabled={records.isFetching} onClick={() => void records.refetch()}>Try again</Button>
        </FormError>
      )}
      {notice && <p role="status">{notice}</p>}
      {issued && (
        <Card role="region" aria-label="New key">
          <CardHeader>
            <CardTitle className="wrap-anywhere">New key for {issued.access.name}</CardTitle>
            <CardDescription>
              Save this key in a secret manager now. Leaving the page or dismissing it hides the value permanently.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid min-w-0 gap-3">
            <p className="wrap-anywhere text-sm">Key ID {issued.secret_id}</p>
            <code ref={keyValue} tabIndex={-1} className="select-all rounded-md bg-muted p-3 text-sm wrap-anywhere">
              {issued.secret}
            </code>
            <Button className="justify-self-start" onClick={() => { setIssued(undefined); lock(false); }}>
              Dismiss key
            </Button>
          </CardContent>
        </Card>
      )}
      {action?.kind === "create" && (
        <AccessEditor action={action} pending={pending} error={error} cancel={() => choose()} save={save} />
      )}
      {records.data?.length === 0 && !action && <p>No applications in this workspace yet.</p>}
      {!!records.data?.length && (
        <div className="actions">
          <Filter label="Find application or permission" value={term} set={search} />
          <span className="subtle" role="status">{resultCount(visible?.length ?? 0, records.data.length, "application")}</span>
        </div>
      )}
      {term && !visible?.length && records.isSuccess && <p>No matching applications.</p>}
      {visible?.map((record) => {
        const revoked = record.status === "revoked";
        const active = record.secrets.filter((key) => key.status === "active").length;
        const open = action && action.kind !== "create" && action.record.access_id === record.access_id;
        return (
          <Card key={record.access_id} role="region" aria-label={record.name} className="min-w-0">
            <CardHeader>
              <CardTitle className="flex flex-wrap items-center gap-2 wrap-anywhere">
                {record.name} <Badge variant="outline">{record.status}</Badge>
              </CardTitle>
              <CardDescription className="wrap-anywhere">Access ID {record.access_id}</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <ul aria-label="Permissions" className="flex flex-wrap gap-2">
                {record.permissions.map((name) => (
                  <li className="rounded-md bg-muted px-2 py-1 font-mono text-xs wrap-anywhere" key={name}>{name}</li>
                ))}
              </ul>
              <ul aria-label="Keys" className="grid divide-y text-sm">
                {record.secrets.map((key) => (
                  <li key={key.secret_id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                    <div className="grid min-w-0 gap-1">
                      <span className="wrap-anywhere">{key.secret_id} · {key.status}</span>
                      <span className="text-muted-foreground">
                        Created {when(key.created_at)} · {key.last_used_at ? `Last used ${when(key.last_used_at)}` : "Never used"}
                        {key.expires_at && ` · Expiry ${when(key.expires_at)}`}
                      </span>
                    </div>
                    {!revoked && key.status === "active" && (
                      <Button variant="outline" disabled={busy} onClick={() => choose({ kind: "revoke", record, secret: key.secret_id })}>
                        Revoke key
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
              {!revoked && (
                <>
                  {active >= 2 && <p className="text-sm">Wait for a key to expire or revoke one before rotating again.</p>}
                  <div className="flex flex-wrap gap-2">
                    <Button variant="outline" disabled={busy} onClick={() => choose({ kind: "edit", record })}>Edit access</Button>
                    <Button variant="outline" disabled={busy || active >= 2} onClick={() => choose({ kind: "rotate", record })}>
                      <KeyRound aria-hidden /> Rotate key
                    </Button>
                    <Button variant="outline" disabled={busy} onClick={() => choose({ kind: "toggle", record })}>
                      {record.status === "active" ? "Disable" : "Enable"}
                    </Button>
                    <Button variant="outline" disabled={busy} onClick={() => choose({ kind: "revoke", record })}>
                      Revoke access
                    </Button>
                  </div>
                </>
              )}
              {open && <AccessEditor action={action} pending={pending} error={error} cancel={() => choose()} save={save} />}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}

function AccessEditor({ action, pending, error, cancel, save }: {
  action: Action;
  pending: boolean;
  error?: string;
  cancel: () => void;
  save: (change: AccessChange) => void;
}) {
  const record = action.kind === "create" ? undefined : action.record;
  const [name, setName] = useState(record?.name ?? "");
  const [tasks, setTasks] = useState(record?.permissions.join("\n") ?? "");
  const [seconds, setSeconds] = useState("86400");
  const shared = { pending, onCancel: cancel };
  const failure = error && <FormError>{error}</FormError>;
  if (action.kind === "create" || action.kind === "edit") {
    const permissions = tasks.split(/\s+/).filter(Boolean);
    const missing = WORKFLOW_PERMISSIONS.filter((task) => !permissions.includes(task));
    const review = ["agent.publishing.review@0.1.0", WORKFLOW_PERMISSIONS[0]!].filter((task) => !permissions.includes(task));
    const valid = permissions.length > 0 && permissions.length <= 64 &&
      permissions.every((token) => /^[a-z0-9_.@-]{1,128}$/.test(token)) &&
      permissions.length === new Set(permissions).size;
    const body = { name: name.trim(), permissions };
    // Renaming alone must not send an old permission list back to the gateway.
    const changes = {
      ...(body.name !== record?.name && { name: body.name }),
      ...(permissions.join("\n") !== record?.permissions.join("\n") && { permissions }),
    };
    return (
      <Ask
        {...shared}
        title={record ? `Edit ${record.name}` : "New application"}
        action={record ? "Save changes" : "Create and show key"}
        blocked={!body.name || !valid || !Object.keys(changes).length}
        onAction={() => save(record ? { action: "update", id: record.access_id, body: changes } : { action: "create", body })}
      >
        <Field>
          <FieldLabel>Application name</FieldLabel>
          <Input value={name} maxLength={80} autoComplete="off" onChange={(event) => setName(event.target.value)} />
        </Field>
        <Field>
          <FieldLabel>Permissions</FieldLabel>
          <Textarea rows={3} value={tasks} autoComplete="off" spellCheck={false} onChange={(event) => setTasks(event.target.value)} />
          <FieldDescription>Enter one permission per line. Changes apply to pending jobs too.</FieldDescription>
        </Field>
        <div className="flex flex-wrap gap-2">
          {VERSIONS.map((v) => {
            const permission = `capability.publishing.proofread@${v}`;
            return (
              <Button key={v} variant="outline" disabled={permissions.includes(permission) || pending}
                onClick={() => setTasks([...permissions, permission].join("\n"))}>
                <Plus aria-hidden /> Proofreading {v}
              </Button>
            );
          })}
          <Button variant="outline" disabled={pending || !missing.length || permissions.length + missing.length > 64}
            onClick={() => setTasks([...permissions, ...missing].join("\n"))}>
            <Plus aria-hidden /> Brief and proofread
          </Button>
          <Button variant="outline" disabled={pending || !review.length || permissions.length + review.length > 64}
            onClick={() => setTasks([...permissions, ...review].join("\n"))}>
            <Plus aria-hidden /> Review agent
          </Button>
        </div>
        <p className="text-sm text-muted-foreground">
          Brief and proofread adds both steps. The application can also run each step separately.
          The workspace must allow both versions for the workflow to run.
          Review agent adds the agent and source brief. A second step also needs proofreading 0.2.0.
        </p>
        <fieldset className="grid gap-2">
          <legend className="mb-2 text-sm font-medium">MCP access</legend>
          {(["incoming", "outgoing"] as const).map((direction) => {
            const permission = `mcp.${direction}`;
            const selected = permissions.includes(permission);
            return (
              <label key={direction} className="flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-1" checked={selected}
                  disabled={pending || (!selected && permissions.length >= 64)}
                  onChange={() => setTasks((selected
                    ? permissions.filter((task) => task !== permission)
                    : [...permissions, permission]).join("\n"))} />
                {direction === "incoming"
                  ? "Incoming MCP · Read granted package metadata"
                  : "Outgoing MCP · Discover tool names on an approved server"}
              </label>
            );
          })}
          <p className="text-sm text-muted-foreground">
            Each direction also needs workspace and local operator approval. Neither permission runs tools or models.
          </p>
        </fieldset>
        {tasks && !valid && <FormError>Use up to 64 distinct names with lowercase letters, numbers, dots, underscores, @ or hyphens.</FormError>}
        {failure}
      </Ask>
    );
  }
  const id = action.record.access_id;
  if (action.kind === "rotate") {
    const overlap = Number(seconds);
    return (
      <Ask {...shared} title={`Rotate the key for ${action.record.name}?`} action="Issue new key"
        blocked={!/^\d+$/.test(seconds) || overlap > 604800}
        onAction={() => save({ action: "rotate", id, body: { overlap_seconds: overlap } })}>
        <Field>
          <FieldLabel>Overlap in seconds</FieldLabel>
          <Input inputMode="numeric" value={seconds} onChange={(event) => setSeconds(event.target.value)} />
          <FieldDescription>Use 0 to expire the old key immediately or allow up to 604800 seconds (7 days). Accepted jobs continue.</FieldDescription>
        </Field>
        {failure}
      </Ask>
    );
  }
  if (action.kind === "toggle") {
    const disabled = action.record.status === "active";
    return (
      <Ask {...shared} title={`${disabled ? "Disable" : "Enable"} ${action.record.name}?`}
        action={disabled ? "Disable application" : "Enable application"} destructive={disabled}
        onAction={() => save({ action: "update", id, body: { disabled } })}>
        {disabled ? "Pending jobs will fail and callbacks will stop." : "Failed jobs will stay stopped."}
        {failure}
      </Ask>
    );
  }
  return (
    <Ask {...shared} title={`Permanently revoke ${action.secret ? "this key" : "all access"} for ${action.record.name}?`}
      action={action.secret ? "Permanently revoke key" : "Permanently revoke access"} destructive
      onAction={() => save({ action: "revoke", id, secret: action.secret })}>
      <p className="wrap-anywhere">
        {action.secret ? `Key ${action.secret}` : "Every key"} will stop working. Affected jobs and pending callbacks will stop.
        This cannot be undone.
      </p>
      {failure}
    </Ask>
  );
}
