import { Button, Input } from "@publikit/ui";
import { Activity, Clock3, Layers3, Timer } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Session } from "./api";
import { FormError } from "./auth-form";
import {
  admin,
  Choice,
  Empty,
  Filter,
  Inspect,
  List,
  Panel,
  params,
  Readout,
  Refresh,
  resultCount,
  segment,
  Status,
  useAction,
  useData,
} from "./controls";
import { type Consumer, Counts, type Health, Hardware, JobList, Metric, number, seconds, useHealth, Workers } from "./Overview";

type Props = { session: Session };

function Concurrency({ session }: Props) {
  const settings = useData<Consumer>(admin + "job-consumer");
  const [draft, set] = useState("");
  const value = Number(draft);
  const edit = useAction(session, () => {
    set("");
    void settings.refetch();
  });
  return (
    <Panel title="Job consumer" action={<Refresh query={settings} />}>
      <Readout query={settings}>
        {(c) => (
          <>
            <p>
              Processing up to <strong>{c.concurrency}</strong> jobs at once · {c.source}
            </p>
            <p className="subtle">
              Default {c.default_concurrency} · Range {c.min_concurrency}–{c.max_concurrency}
            </p>
            {session.user.role !== "viewer" && (
              <div className="actions">
                <Input
                  aria-label="Concurrent jobs"
                  className="max-w-36"
                  type="number"
                  min={c.min_concurrency}
                  max={c.max_concurrency}
                  value={draft}
                  placeholder={String(c.concurrency)}
                  onChange={(e) => set(e.target.value)}
                />
                <Button
                  disabled={
                    edit.busy ||
                    !Number.isInteger(value) ||
                    value < c.min_concurrency ||
                    value > c.max_concurrency ||
                    value === c.concurrency
                  }
                  onClick={() =>
                    edit.ask({
                      path: admin + "job-consumer",
                      method: "PUT",
                      body: { concurrency: value },
                      title: "Change concurrency to " + value + "?",
                      action: "Apply limit",
                      note: "This changes processing capacity for all workspaces. Higher concurrency may increase memory pressure.",
                    })
                  }
                >
                  Change limit
                </Button>
              </div>
            )}
            {edit.confirm}
          </>
        )}
      </Readout>
    </Panel>
  );
}

function GpuLocks({ data }: { data: Health }) {
  const entries = Object.entries(data.gpu_mutex ?? {});
  return (
    <Panel title="GPU locks">
      <div className="facts">
        <div><span>Scheduling</span><b>{data.device?.gpu_mutex_mode || "—"}</b></div>
        {entries.map(([group, holder]) => (
          <div key={group}><span>Group {group}</span><code>{holder?.slice(0, 8) || "Idle"}</code></div>
        ))}
      </div>
      {!entries.length && <p className="subtle">No active locks reported.</p>}
    </Panel>
  );
}

function uptime(seconds?: number) {
  if (seconds == null) return "—";
  const days = Math.floor(seconds / 86400);
  return (days ? days + "d " : "") + Math.floor(seconds / 3600) % 24 + "h " + Math.floor(seconds / 60) % 60 + "m";
}

const statusFromLink = () => window.location.hash === "#jobs/failed" ? "failed" : "All states";

export function Jobs({ session }: Props) {
  const health = useHealth(30000);
  const [term, set] = useState("");
  const [state, select] = useState(statusFromLink);
  useEffect(() => {
    const follow = () => select(statusFromLink());
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);
  function filterStatus(value: string) {
    select(value);
    if (window.location.hash === "#jobs/failed" && value !== "failed")
      window.history.replaceState(window.history.state, "", "#jobs");
  }
  const retry = useAction(session, () => {});
  return (
    <>
      <div className="view-head">
        <h2>Job queue</h2>
        <Refresh query={health} />
      </div>
      <Readout query={health}>
        {(data) => {
          const stats = data.queue_latency;
          const recent = data.recent_jobs ?? [];
          const failures = data.failed_jobs ?? [];
          const states = Array.from(new Set(["All states", state, ...recent.map((job) => job.status), "failed"]));
          const matches = (job: { job_id: string; tenant_id: string; job_type: string; error?: string }) =>
            [job.job_id, job.tenant_id, job.job_type, job.error].join(" ").toLowerCase().includes(term.trim().toLowerCase());
          const visible = recent.filter((job) => (state === "All states" || state === job.status) && matches(job));
          const showFailures = state === "All states" || state === "failed";
          const failed = failures.filter(matches);
          const filtered = Boolean(term || state !== "All states");
          return (
            <>
              <div className="metrics">
                <Metric icon={Layers3} label="Queue depth" color="var(--brand-ink)" value={number(data.queue_depth)} />
                <Metric
                  icon={Clock3}
                  label="Average wait"
                  color="var(--blue)"
                  value={seconds(stats?.queued_avg_seconds)}
                />
                <Metric icon={Timer} label="Median latency" color="var(--teal)" value={seconds(stats?.p50_seconds)} />
                <Metric
                  icon={Activity}
                  label="95th percentile"
                  color="var(--red)"
                  value={seconds(stats?.p95_seconds)}
                  note={stats?.sample_count != null ? number(stats.sample_count) + (stats.sample_count === 1 ? " sample" : " samples") : ""}
                />
              </div>
              {((stats?.p50_seconds ?? 0) > 30 || (stats?.p95_seconds ?? 0) > 120) && (
                <p className="operations-warning" role="status">
                  Elevated queue wait{stats?.window_hours ? " over the last " + stats.window_hours + " hours" : ""}.
                  Check worker health and GPU locks.
                </p>
              )}
              <div className="overview-grid">
                <Panel title="Job distribution"><Counts counts={data.job_counts ?? {}} /></Panel>
                <GpuLocks data={data} />
              </div>
              <div className="actions">
                <Filter label="Find job, task, workspace or error" value={term} set={set} />
                <Choice label="Job status" value={state} values={states} onChange={filterStatus} />
                {filtered && (
                  <Button variant="outline" onClick={() => { set(""); filterStatus("All states"); }}>
                    Clear filters
                  </Button>
                )}
              </div>
              <p className="subtle" role="status">
                Showing {resultCount(visible.length, recent.length, "recent job")}
                {showFailures && " · " + resultCount(failed.length, failures.length, "recent failure")}
              </p>
              <Panel title="Recent jobs">
                <JobList jobs={visible} filtered={filtered} fullId />
              </Panel>
              {retry.confirm}
              {showFailures && <Panel title="Recent failures">
                <List
                  label="Failed jobs"
                  columns={["Task", "Workspace", "Error", "Completed", "Recovery"]}
                  empty="No matching failures."
                  rows={failed.map((job) => ({
                    id: job.job_id,
                    cells: [
                      <>
                        <strong>{job.job_type}</strong>
                        <small>{job.job_id}</small>
                      </>,
                      job.tenant_id,
                      job.error,
                      job.completed_at && new Date(job.completed_at).toLocaleString(),
                      session.user.role !== "viewer" && !retry.busy ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            retry.ask({
                              path: admin + "jobs/" + segment(job.job_id) + "/requeue",
                              method: "POST",
                              title: "Requeue " + job.job_type + "?",
                              action: "Requeue job",
                              note: (
                                <p>
                                  {job.tenant_id} · {job.job_id}. Uses the existing callback key. A second notification
                                  may reach the application.
                                </p>
                              ),
                            })
                          }
                        >
                          Requeue
                        </Button>
                      ) : null,
                    ],
                  }))}
                />
              </Panel>}
            </>
          );
        }}
      </Readout>
      <Concurrency session={session} />
    </>
  );
}

export function System({ session }: Props) {
  const health = useHealth(30000);
  const [keep, setKeep] = useState(true);
  const [result, show] = useState<unknown>();
  const edit = useAction(session, () => {}, show);
  return (
    <>
      <div className="view-head">
        <h2>System health</h2>
        <Refresh query={health} />
      </div>
      <Readout query={health}>
        {(data) => (
          <>
            <div className="overview-grid">
              <Panel title={data.device?.label || "Deployment"}>
                <div className="facts">
                  {Object.entries({
                    Profile: data.device_profile,
                    "Measurement source": data.host?.source,
                    Architecture: data.device?.arch,
                    Target: data.deploy_target,
                    GPUs: data.device?.gpu?.count,
                    "GPU vendor": data.device?.gpu?.vendor,
                    Engine: data.device?.serving,
                    Uptime: uptime(data.host?.uptime_seconds),
                  }).map(([key, value]) => (
                    <div key={key}>
                      <span>{key}</span>
                      <b>{value ?? "—"}</b>
                    </div>
                  ))}
                </div>
              </Panel>
              <Panel title="Resource usage">
                <Hardware data={data} />
              </Panel>
            </div>
            <div className="overview-grid">
              <Panel title="Dependencies">
                <div className="facts">
                  {Object.entries({ Gateway: data.gateway, PostgreSQL: data.postgres, "Queue store": data.redis }).map(
                    ([label, item]) => (
                      <div key={label}>
                        <span>{label}</span>
                        <Status value={item?.status ?? "unknown"} />
                      </div>
                    ),
                  )}
                </div>
              </Panel>
              <Panel title="Worker probes">
                <Workers data={data} />
              </Panel>
            </div>
            <div className="overview-grid">
              <GpuLocks data={data} />
              <Panel title="Tunnel" action={<Status value={data.tunnel?.available ? data.tunnel.status ?? "unknown" : "unavailable"} />}>
                {data.tunnel?.available ? (
                  <div className="facts">
                    {Object.entries({
                      Process: data.tunnel.process_running,
                      Configuration: data.tunnel.config_present,
                      Credentials: data.tunnel.credentials_present,
                    }).map(([name, ok]) => (
                      <div key={name}><span>{name}</span>
                        <Status value={ok == null ? "unknown" : name === "Process" ? (ok ? "running" : "down") : ok ? "configured" : "missing"} />
                      </div>
                    ))}
                  </div>
                ) : <p className="subtle">No host tunnel probe available.</p>}
              </Panel>
            </div>
            <Panel
              title="Maintenance"
              action={
                <Status
                  value={data.maintenance_mode == null ? "unknown" : data.maintenance_mode ? "enabled" : "disabled"}
                />
              }
            >
              <p className="subtle">
                {number(data.queue_depth)} waiting in the queue. Maintenance pauses admission across workspaces.
              </p>
              {session.user.role !== "viewer" && data.maintenance_mode != null && (
                <>
                  <div className="actions">
                    <Button
                      variant="outline"
                      disabled={edit.busy}
                      onClick={() =>
                        edit.ask({
                          method: "POST",
                          path: admin + "maintenance/enable",
                          body: { enabled: !data.maintenance_mode },
                          title: data.maintenance_mode ? "Leave maintenance?" : "Enter maintenance?",
                          note: data.maintenance_mode
                            ? "New requests will be accepted again."
                            : "All workspaces will be affected until maintenance ends.",
                          action: data.maintenance_mode ? "Resume service" : "Enable maintenance",
                          destructive: !data.maintenance_mode,
                        })
                      }
                    >
                      {data.maintenance_mode ? "Leave maintenance" : "Enable maintenance"}
                    </Button>
                    <Button
                      variant="outline"
                      disabled={edit.busy}
                      onClick={() =>
                        edit.ask({
                          method: "POST",
                          path: admin + "maintenance/drain?leave_maintenance_on=" + keep,
                          title: "Drain the queue?",
                          action: "Start drain",
                          destructive: true,
                          note: keep
                            ? "New requests will remain paused after draining."
                            : "Admission will resume after draining.",
                        })
                      }
                    >
                      Drain queue
                    </Button>
                    <label>
                      <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} /> Stay in
                      maintenance after drain
                    </label>
                  </div>
                  {edit.confirm}
                  {result != null && <Inspect value={result} label="Last operation" />}
                </>
              )}
            </Panel>
            <Panel title="Troubleshooting">
              <ul className="grid gap-3 text-sm">
                <li><strong>Gateway unavailable.</strong> Check storage and queue connectivity in Dependencies.</li>
                <li><strong>Jobs waiting.</strong> Review <a className="sub-link" href="#jobs">queue latency</a>, worker probes and GPU locks before draining the queue.</li>
                {session.user.role !== "viewer" && <li><strong>Worker down.</strong> Open <a className="sub-link" href="#logs">service logs</a> and inspect the affected service.</li>}
                <li><strong>Scheduled maintenance.</strong> Check pending jobs and confirm admission resumes after maintenance. Model publication remains disabled.</li>
              </ul>
            </Panel>
          </>
        )}
      </Readout>
    </>
  );
}

type Service = { service: string; status: string };
function LogView({ service, tail }: { service: string; tail: string }) {
  const path = admin + "logs/" + segment(service);
  const [live, setLive] = useState(false);
  const [attempt, retry] = useState(0);
  const [lines, append] = useState<string[]>([]);
  const [error, fail] = useState(false);
  const [term, set] = useState("");
  const [scroll, follow] = useState(true);
  const output = useRef<HTMLPreElement>(null);
  const logs = useData<{ lines: string[] }>(path + "?tail=" + tail, undefined, !live);
  useEffect(() => {
    if (!live) return;
    const stream = new EventSource(path + "/stream?tail=" + tail);
    let active = true;
    function close() {
      if (!active) return;
      active = false;
      stream.close();
    }
    function disconnect() {
      if (!active) return;
      close();
      fail(true);
    }
    stream.onmessage = (event) => {
      if (!active) return;
      try {
        const { line } = JSON.parse(event.data);
        if (typeof line !== "string") return disconnect();
        append((old) => [...old.slice(-999), line]);
      } catch {
        disconnect();
      }
    };
    stream.onerror = disconnect;
    return close;
  }, [live, path, tail, attempt]);
  useEffect(() => {
    if (live && scroll && output.current) output.current.scrollTop = output.current.scrollHeight;
  }, [lines, live, scroll, term]);
  function connect(start: boolean) {
    append([]);
    fail(false);
    setLive(start);
    retry((n) => n + 1);
  }
  function text(values: string[]) {
    const needle = term.trim().toLowerCase();
    const visible = values.filter((v) => v.toLowerCase().includes(needle));
    if (!values.length) return <Empty>{live && !error ? "Waiting for log lines…" : "No log lines."}</Empty>;
    return (
      <>
        <span className="subtle">{resultCount(visible.length, values.length, "line")}{live && " · Last 1,000 kept"}</span>
        <pre className="code-view" ref={output} tabIndex={0} aria-label="Log output">
          {visible.length ? visible.join("\n") : "No matching lines."}
        </pre>
      </>
    );
  }
  return (
    <Panel title={service} action={
      <div className="actions">
        {!live && <Refresh query={logs} />}
        {error && <Button onClick={() => connect(true)}>Reconnect</Button>}
        <Button variant="outline" onClick={() => connect(!live)}>
          {live ? "Stop stream" : "Follow live"}
        </Button>
      </div>
    }>
      <div className="actions">
        <Filter label="Filter log lines" value={term} set={set} />
        {live && <label><input type="checkbox" checked={scroll} onChange={(e) => follow(e.target.checked)} /> Auto-scroll</label>}
      </div>
      {error && <FormError>The stream stopped. Reconnecting reloads the latest lines.</FormError>}
      {live ? text(lines) : <Readout query={logs}>{(data) => text(data.lines)}</Readout>}
    </Panel>
  );
}
export function Logs() {
  const list = useData<{ services: Service[] }>(admin + "logs/services");
  const [service, select] = useState("");
  const [tail, change] = useState("100");
  return (
    <>
      <div className="view-head">
        <h2>Service logs</h2>
        <Refresh query={list} />
      </div>
      <Readout query={list}>
        {({ services }) => {
          const active = services.filter((s) => s.status === "running");
          const selected = active.find((s) => s.service === service);
          if (services.some((s) => s.status === "docker_error")) {
            return <Empty>Cannot reach the log relay. Check the relay and refresh the service list.</Empty>;
          }
          if (services.length && services.every((s) => s.status === "unavailable")) {
            return <Empty>Service logs are disabled. Ask a platform administrator to configure the log relay.</Empty>;
          }
          return active.length ? (
            <>
              <p className="text-sm text-muted-foreground">
                Showing operational summaries from running services. Request details and private content are omitted.
              </p>
              <div className="actions">
                <Choice
                  label="Select service"
                  value={selected?.service ?? ""}
                  onChange={select}
                  values={active.map((s) => s.service)}
                />
                <Choice label="Lines" value={tail} onChange={change} values={["50", "100", "250", "500"]} />
                {selected && <Status value={selected.status} />}
              </div>
              {selected ? (
                <LogView key={service + ":" + tail} service={selected.service} tail={tail} />
              ) : (
                <Empty>Choose a service to load its logs.</Empty>
              )}
            </>
          ) : (
            <Empty>No services available.</Empty>
          );
        }}
      </Readout>
    </>
  );
}

type Entry = { id: string; tenant_id?: string; actor: string; action: string; created_at: string; details: unknown };
export function Audit({ session }: Props) {
  const [dirty, markDirty] = useState(false);
  const [filters, set] = useState("limit=100");
  const path = admin + "audit";
  const audit = useData<{ items: Entry[] }>(path + "?" + filters);
  return (
    <>
      <div className="view-head">
        <h2>Audit trail</h2>
        <Refresh query={audit} />
      </div>
      <Panel
        title="Activity"
        action={
          session.user.role === "admin" && !dirty && (
            <a className="sub-link" href={path + "/export?" + filters} download>
              Export filtered CSV
            </a>
          )
        }
      >
        <form
          className="actions audit-filters"
          onChange={() => markDirty(true)}
          onReset={() => { set("limit=100"); markDirty(false); }}
          onSubmit={(e) => {
            e.preventDefault();
            const fields = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
            if (fields.since) fields.since = new Date(fields.since).toISOString();
            set(params(fields));
            markDirty(false);
          }}
        >
          <label>Workspace<Input name="tenant_id" className="max-w-44" aria-label="Workspace" /></label>
          <label>Actor<Input name="actor" className="max-w-44" aria-label="Actor" /></label>
          <label>Action<Input name="action" className="max-w-44" aria-label="Action" /></label>
          <label>Since<Input name="since" className="max-w-60" type="datetime-local" aria-label="Since" /></label>
          <label>Event limit
            <select className="rounded-md border bg-card px-2 py-1.5" name="limit" defaultValue="100">
              {[50, 100, 250, 500].map((limit) => <option key={limit}>{limit}</option>)}
            </select>
          </label>
          <Button type="submit">Apply filters</Button>
          <Button type="reset" variant="outline">
            Clear
          </Button>
        </form>
        {dirty && <p role="status" className="subtle">Apply the filters to update the results.</p>}
        <Readout query={audit}>
          {({ items }) => (
            <List
              label={"Last " + new URLSearchParams(filters).get("limit") + " events"}
              columns={["Time", "Actor", "Action", "Workspace", "Event"]}
              rows={items.map((item) => ({
                id: item.id,
                cells: [
                  new Date(item.created_at).toLocaleString(),
                  item.actor,
                  item.action,
                  item.tenant_id,
                  <Inspect value={item.details} />,
                ],
              }))}
            />
          )}
        </Readout>
      </Panel>
    </>
  );
}
