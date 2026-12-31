import { Button, Input } from "@publikit/ui";
import { Activity, Clock3, Layers3, Timer } from "lucide-react";
import { useEffect, useState } from "react";
import type { Session } from "./api";
import { FormError } from "./auth-form";
import {
  admin,
  Choice,
  Code,
  Empty,
  Filter,
  Inspect,
  List,
  Panel,
  params,
  Readout,
  Refresh,
  segment,
  Status,
  useAction,
  useData,
} from "./controls";
import { type Consumer, Hardware, JobList, Metric, number, seconds, useHealth, Workers } from "./Overview";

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

export function Jobs({ session }: Props) {
  const health = useHealth();
  const [term, set] = useState("");
  const [state, select] = useState("All states");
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
          const states = Array.from(new Set(["All states", state, ...recent.map((job) => job.status)]));
          const matches = (job: { job_id: string; tenant_id: string; job_type: string }) =>
            [job.job_id, job.tenant_id, job.job_type].join(" ").toLowerCase().includes(term.trim().toLowerCase());
          return (
            <>
              <div className="metrics">
                <Metric icon={Layers3} label="Queue depth" color="var(--violet)" value={number(data.queue_depth)} />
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
                  note={stats?.sample_count != null ? number(stats.sample_count) + " samples" : ""}
                />
              </div>
              <div className="actions">
                <Filter label="Find job, task or workspace" value={term} set={set} />
                <Choice label="Recent job status" value={state} values={states} onChange={select} />
              </div>
              <Panel title="Recent jobs">
                <JobList jobs={recent.filter((j) => matches(j) && (state === "All states" || state === j.status))} />
              </Panel>
              <Panel title="Recent failures">
                {retry.confirm}
                <List
                  label="Failed jobs"
                  columns={["Task", "Workspace", "Error", "Completed", "Recovery"]}
                  empty="No matching failures."
                  rows={(data.failed_jobs ?? []).filter(matches).map((job) => ({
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
              </Panel>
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
                    "Active GPU groups": Object.keys(data.gpu_mutex ?? {}).join(", ") || "—",
                    Engine: data.device?.serving,
                    Uptime:
                      data.host?.uptime_seconds == null
                        ? null
                        : number(Math.floor(data.host.uptime_seconds / 3600)) + " h",
                    Tunnel: data.tunnel?.available ? data.tunnel.status : "Unavailable",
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
          </>
        )}
      </Readout>
    </>
  );
}

type Service = { service: string; status: string };
function LogView({ service, tail }: { service: string; tail: string }) {
  const path = admin + "logs/" + segment(service);
  const [live, follow] = useState(false);
  const [lines, append] = useState<string[]>([]);
  const [error, fail] = useState(false);
  const [term, set] = useState("");
  const logs = useData<{ lines: string[] }>(path + "?tail=" + tail, undefined, !live);
  useEffect(() => {
    if (!live) return;
    const stream = new EventSource(path + "/stream?tail=" + tail);
    stream.onmessage = (event) => {
      try {
        const { line } = JSON.parse(event.data);
        if (typeof line === "string") append((old) => [...old.slice(-999), line]);
      } catch {
        stream.close();
        fail(true);
      }
    };
    stream.onerror = () => {
      stream.close();
      fail(true);
    };
    return () => stream.close();
  }, [live, path, tail]);
  const text = (values: string[]) => (
    <Code
      value={values.filter((v) => v.toLowerCase().includes(term.toLowerCase())).join("\n") || "No matching lines."}
    />
  );
  return (
    <Panel
      title={service}
      action={
        <div className="actions">
          {!live && <Refresh query={logs} />}
          <Button
            variant="outline"
            onClick={() => {
              append([]);
              fail(false);
              follow(!live);
            }}
          >
            {live ? "Stop stream" : "Follow live"}
          </Button>
        </div>
      }
    >
      <Filter label="Filter log lines" value={term} set={set} />
      {error && <FormError>The stream stopped. Stop and start it again to reconnect.</FormError>}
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
          session.user.role === "admin" && (
            <a className="sub-link" href={path + "/export?" + filters} download>
              Export filtered CSV
            </a>
          )
        }
      >
        <form
          className="actions"
          onSubmit={(e) => {
            e.preventDefault();
            const fields = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
            if (fields.since) fields.since = new Date(fields.since).toISOString();
            set(params({ ...fields, limit: "100" }));
          }}
        >
          <Input name="tenant_id" className="max-w-44" aria-label="Workspace" placeholder="Workspace" />
          <Input name="actor" className="max-w-44" aria-label="Actor" placeholder="Actor" />
          <Input name="action" className="max-w-44" aria-label="Action" placeholder="Action" />
          <Input name="since" className="max-w-60" type="datetime-local" aria-label="Since" />
          <Button type="submit">Apply filters</Button>
          <Button type="reset" variant="outline" onClick={() => set("limit=100")}>
            Clear
          </Button>
        </form>
        <Readout query={audit}>
          {({ items }) => (
            <List
              label="Last 100 events"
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
