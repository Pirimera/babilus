import { Button } from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  ArrowUpRight,
  Boxes,
  CircleCheck,
  Clock3,
  Cpu,
  Database,
  HardDrive,
  Layers3,
  ListTodo,
  MemoryStick,
  RefreshCw,
  Server,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { getReady } from "./api";
import { FormError } from "./auth-form";
import { admin, Empty, List, Panel, Readout, Status, useData } from "./controls";

type Capacity = { used_bytes?: number; total_bytes?: number; percent?: number; label?: string; path?: string };
export type Job = {
  job_id: string;
  job_type: string;
  tenant_id: string;
  status: string;
  priority?: number | string;
  error?: string;
  completed_at?: string;
};
export type Consumer = {
  concurrency: number;
  default_concurrency: number;
  min_concurrency: number;
  max_concurrency: number;
  source: string;
};
export type Health = {
  gateway?: { status: string };
  postgres?: { status: string };
  redis?: { status: string };
  gpu_mutex?: Record<string, string>;
  workers?: Record<string, string>;
  queue_depth?: number;
  job_counts?: Record<string, number>;
  maintenance_mode?: boolean;
  recent_jobs?: Job[];
  failed_jobs?: Job[];
  job_consumer?: Consumer;
  queue_latency?: {
    p50_seconds?: number | null;
    p95_seconds?: number | null;
    queued_avg_seconds?: number | null;
    window_hours?: number;
    sample_count?: number;
  };
  device_profile?: string;
  deploy_target?: string;
  device?: {
    label?: string; arch?: string; serving?: string; gpu_mutex_mode?: string;
    gpu?: { vendor?: string; count?: number; memory_gb?: number; memory_type?: string };
  };
  host?: {
    source?: string;
    uptime_seconds?: number;
    memory?: Capacity;
    disks?: Capacity[];
    gpu_vram?: Capacity & { devices?: (Capacity & { name?: string })[] };
    gpu_activity?: { devices: { name: string; utilization_percent: number | null }[] };
  };
  tunnel?: {
    available: boolean; status?: string;
    process_running?: boolean; config_present?: boolean; credentials_present?: boolean;
  };
};
export const useHealth = (interval?: number) => useData<Health>(admin + "health/detail", interval);
export function number(value?: number | null) {
  return value == null ? "—" : value.toLocaleString("en", { maximumFractionDigits: 2 });
}
export function seconds(value?: number | null) {
  return value == null ? "—" : number(value) + " s";
}
export function size(value?: number | null) {
  if (value == null) return "—";
  return value < 2 ** 30 ? number(value / 2 ** 20) + " MiB" : number(value / 2 ** 30) + " GiB";
}

export function JobList({ jobs, filtered, fullId }: { jobs: Job[]; filtered?: boolean; fullId?: boolean }) {
  return (
    <List
      label="Recent jobs"
      columns={["Task", "Workspace", "Priority", "Status"]}
      empty={filtered ? "No matching jobs." : "No jobs recorded."}
      rows={jobs.map((job) => ({
        id: job.job_id,
        cells: [
          <div className="flex items-center gap-2.5">
            <span className="task-icon">
              <Boxes size={15} />
            </span>
            <div>
              <strong>{job.job_type}</strong>
              <small className="job-id" title={job.job_id}>{fullId || job.job_id.length <= 12 ? job.job_id : job.job_id.slice(0, 12) + "…"}</small>
            </div>
          </div>,
          job.tenant_id,
          job.priority,
          <Status value={job.status} />,
        ],
      }))}
    />
  );
}

export function Hardware({ data }: { data: Health }) {
  const { host } = data;
  const devices = host?.gpu_activity?.devices ?? [];
  function meter(label: string, icon: LucideIcon, item: Capacity, color: string, key: string) {
    const Icon = icon;
    const percent = item.percent;
    return (
      <div key={key} className="metric-track">
        <div>
          <Icon size={16} aria-hidden />
          <span>{label}</span>
          {item.total_bytes != null && (
            <small>
              {size(item.used_bytes)} / {size(item.total_bytes)}
            </small>
          )}
          <b>{percent == null ? "—" : number(percent) + "%"}</b>
        </div>
        {percent != null && (
          <div
            className="meter-rail"
            role="meter"
            aria-label={label}
            aria-valuenow={percent}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <i style={{ background: color, width: Math.max(0, Math.min(percent, 100)) + "%" }} />
          </div>
        )}
      </div>
    );
  }
  return (
    <div className="grid gap-5">
      {devices.map((gpu, i) =>
        meter(gpu.name || "GPU", Cpu, { percent: gpu.utilization_percent ?? undefined }, "var(--brand-ink)", "gpu-" + i),
      )}
      {host?.memory && meter("Memory", MemoryStick, host.memory, "var(--teal)", "memory")}
      {devices.some((gpu) => gpu.utilization_percent == null) && (
        <p className="subtle">GPU utilization is unavailable for devices marked with a dash.</p>
      )}
      {host?.gpu_vram?.devices?.length ? host.gpu_vram.devices.map((gpu, i) =>
        meter("VRAM · " + (gpu.name || i), Cpu, gpu, "var(--blue)", "vram-" + i),
      ) : host?.gpu_vram && meter("GPU memory", Cpu, host.gpu_vram, "var(--blue)", "vram")}
      {host?.disks?.map((disk, i) =>
        meter(disk.label || disk.path || "Storage", HardDrive, disk, "var(--amber)", "disk-" + i),
      )}
      {!devices.length && !host?.memory && !host?.gpu_vram && !host?.disks?.length && (
        <Empty>No device measurements available.</Empty>
      )}
    </div>
  );
}

export function Counts({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts);
  const sum = entries.reduce((n, [, count]) => n + count, 0);
  const palette: Record<string, string> = {
    completed: "var(--teal)",
    processing: "var(--brand-ink)",
    running: "var(--brand-ink)",
    failed: "var(--red)",
    queued: "var(--blue)",
    pending: "var(--amber)",
  };
  let start = 0;
  const segments = entries.map(([name, n]) => {
    const color = palette[name] ?? "hsl(var(--muted-foreground))";
    const begin = start;
    start += sum ? (100 * n) / sum : 0;
    return { name, n, color, arc: color + " " + begin + "% " + start + "%" };
  });
  if (!entries.length) return <Empty>No jobs recorded.</Empty>;
  return (
    <div className="job-chart">
      <div
        className="job-ring"
        style={{ background: sum ? "conic-gradient(" + segments.map((s) => s.arc).join(",") + ")" : undefined }}
      >
        <div>
          <strong>{number(sum)}</strong>
          <span>Total jobs</span>
        </div>
      </div>
      <dl>
        {segments.map(({ name, n, color }) => (
          <div key={name}>
            <dt>
              <i style={{ background: color }} />
              {name.replaceAll("_", " ")}
            </dt>
            <dd>{number(n)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function Metric({
  icon: Icon,
  label,
  value,
  note,
  color,
  href,
}: {
  icon: LucideIcon;
  label: string;
  value: ReactNode;
  note?: ReactNode;
  color: string;
  href?: string;
}) {
  const body = (
    <>
      <div>
        <span style={{ color }}>
          <Icon size={18} />
        </span>
        {label}
        {href && <ArrowUpRight aria-hidden className="ms-auto size-4" />}
      </div>
      <strong>{value}</strong>
      {note && <small>{note}</small>}
    </>
  );
  return href ? (
    <a className="metric-box" href={href}>
      {body}
    </a>
  ) : (
    <div className="metric-box">{body}</div>
  );
}

export function Workers({ data }: { data: Health }) {
  const list = Object.entries(data.workers ?? {});
  return list.length ? (
    <div className="worker-grid">
      {list.map(([name, state]) => (
        <div key={name}>
          <Server size={16} aria-hidden />
          <span>{name}</span>
          <Status value={state} />
        </div>
      ))}
    </div>
  ) : (
    <Empty>No worker probes on this profile.</Empty>
  );
}

function Dashboard({ data }: { data: Health }) {
  const workers = Object.values(data.workers ?? {});
  const times = data.queue_latency;
  return (
    <>
      <div className="metrics">
        <Metric
          icon={Layers3}
          label="Queue depth"
          value={number(data.queue_depth)}
          color="var(--brand-ink)"
          href="#jobs"
          note={data.job_consumer ? number(data.job_consumer.concurrency) + " concurrent jobs" : "Waiting to start"}
        />
        <Metric
          icon={Activity}
          label="Workers online"
          color="var(--teal)"
          href="#system"
          value={
            workers.length ? (
              <>
                {workers.filter((w) => w === "ok").length}
                <span> / {workers.length}</span>
              </>
            ) : (
              "—"
            )
          }
          note={!workers.length ? "No local probes" : workers.every((w) => w === "ok") ? "All workers ready" : "Check worker probes"}
        />
        <Metric
          icon={Clock3}
          label="Queue latency"
          color="var(--blue)"
          value={seconds(times?.p95_seconds)}
          note={"95th percentile" + (times?.window_hours ? " · " + times.window_hours + "h" : "")}
          href="#jobs"
        />
        <Metric
          icon={TriangleAlert}
          label="Failed jobs"
          color="var(--red)"
          href="#jobs/failed"
          value={data.job_counts ? number(data.job_counts.failed ?? 0) : "—"}
          note="Recorded failures"
        />
      </div>
      <div className="overview-grid">
        <Panel
          title="Job distribution"
          action={
            <a href="#jobs" className="sub-link">
              View jobs <ArrowUpRight />
            </a>
          }
        >
          <Counts counts={data.job_counts ?? {}} />
        </Panel>
        <Panel
          title="Resource usage"
          action={
            <a href="#system" className="sub-link">
              System <ArrowUpRight />
            </a>
          }
        >
          <Hardware data={data} />
        </Panel>
      </div>
      <div className="overview-grid secondary-grid">
        <Panel title="Recent jobs" action={<ListTodo className="size-4 text-muted-foreground" />}>
          <JobList jobs={(data.recent_jobs ?? []).slice(0, 5)} />
        </Panel>
        <Panel title="Workers" action={<Activity className="size-4 text-muted-foreground" />}>
          <Workers data={data} />
        </Panel>
      </div>
    </>
  );
}

export function Overview() {
  const [live, setLive] = useState(true);
  const interval = live ? 30000 : false;
  const ready = useQuery({
    queryKey: ["ready"],
    queryFn: ({ signal }) => getReady(signal),
    retry: false,
    refetchInterval: interval,
  });
  const detail = useHealth(interval || undefined);
  const available = ready.data?.ready && !ready.data.maintenance_mode;
  return (
    <>
      <div className="view-head">
        <div>
          <h2>System overview</h2>
          <p className="subtle">
            {detail.data?.device?.label ?? ready.data?.device_profile}
            {detail.dataUpdatedAt > 0 && " · Updated " + new Date(detail.dataUpdatedAt).toLocaleTimeString("en-GB")}
          </p>
        </div>
        <div className="actions">
          <Button size="sm" variant="ghost" aria-pressed={live} onClick={() => setLive(!live)}>
            <i className={"signal " + (live ? "active" : "")} />
            {live ? "Live · 30s" : "Paused"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={ready.isFetching || detail.isFetching}
            onClick={() => {
              void ready.refetch();
              void detail.refetch();
            }}
          >
            <RefreshCw aria-hidden />
            Refresh
          </Button>
        </div>
      </div>
      {ready.isPending && <p role="status">Checking the gateway…</p>}
      {ready.isError && <FormError>Gateway status unavailable. {ready.error.message}</FormError>}
      {ready.isSuccess && (
        <div className={"health-ribbon " + (available ? "up" : "down")}>
          {available ? <CircleCheck size={18} /> : <TriangleAlert size={18} />}
          <strong>{ready.data.maintenance_mode
            ? "Maintenance mode is on"
            : available ? "Gateway is ready" : "Gateway is not ready"}</strong>
          <div>
            {Object.entries(ready.data.dependencies).map(([name, state]) => (
              <span key={name} className={state}>
                <Database size={14} aria-hidden />
                {name + ": " + state}
              </span>
            ))}
          </div>
        </div>
      )}
      <Readout query={detail}>{(data) => <Dashboard data={data} />}</Readout>
    </>
  );
}
