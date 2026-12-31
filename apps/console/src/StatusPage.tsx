import { Button, Card } from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Check, CircleAlert, Clock3, Database, Layers3, Radio, RefreshCw, Server, Wrench } from "lucide-react";
import { useEffect } from "react";

import { Appearance, Brand } from "./Appearance";
import "./status.css";

const states = {
  operational: [Check, "Core services operational", "The gateway is ready to accept requests."],
  maintenance: [Wrench, "Maintenance in progress", "New requests are paused. Check again shortly."],
  disrupted: [CircleAlert, "Service disruption", "A required service is unavailable. Requests may fail."],
  unavailable: [CircleAlert, "Status unavailable", "The latest check could not be completed. We’ll try again automatically."],
  checking: [Radio, "Checking services…", "Waiting for a response from the gateway."],
} as const;

async function serviceStatus({ signal }: { signal: AbortSignal }) {
  const response = await fetch("/v1/console/status", {
    signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]),
    credentials: "omit",
    cache: "no-store",
  });
  if (!response.ok) throw new Error("Status unavailable");
  const { state, storage_available: storage, queue_available: queue } = await response.json();
  if (
    typeof storage !== "boolean" || typeof queue !== "boolean" ||
    (storage && queue ? state !== "operational" && state !== "maintenance" : state !== "disrupted")
  ) throw new Error("Invalid status");
  return { state: state as "operational" | "maintenance" | "disrupted", storage, queue };
}

export default function StatusPage() {
  useEffect(() => {
    document.title = "System status · Babilus";
  }, []);
  const query = useQuery({
    queryKey: ["service-status"],
    queryFn: serviceStatus,
    networkMode: "always",
    retry: false,
    refetchInterval: 30_000,
  });
  // Do not keep an old green result on screen if a later check failed.
  const data = query.isSuccess ? query.data : undefined;
  const state = data?.state ?? (query.isPending ? "checking" : "unavailable");
  const [Icon, title, detail] = states[state];
  const updated = query.isError ? query.errorUpdatedAt : query.dataUpdatedAt;
  const components = [
    [Server, "API gateway", data && true],
    [Database, "Data storage", data?.storage],
    [Layers3, "Queue storage", data?.queue],
  ] as const;
  return (
    <div className="status-page">
      <header>
        <div className="status-wrap">
          <Brand />
          <Appearance />
          <a className="sub-link" href="/">Open Console <ArrowUpRight size={16} /></a>
        </div>
      </header>
      <main className="status-wrap">
        <div className="status-heading">
          <h1>System status</h1>
          <Button variant="outline" size="sm" disabled={query.isFetching} onClick={() => void query.refetch()}>
            <RefreshCw aria-hidden /> Refresh
          </Button>
        </div>
        <Card className="status-report">
          <div className="status-summary" data-state={state} role="status">
            <span><Icon aria-hidden /></span>
            <div>
              <h2>{title}</h2>
              <p>{detail}</p>
            </div>
          </div>
          <ul aria-label="Core services">
            {components.map(([Symbol, name, available]) => (
              <li key={name}>
                <Symbol size={19} aria-hidden />
                <span>{name}</span>
                <strong data-available={available}>
                  {available === undefined ? "Unknown" : available ? "Operational" : "Unavailable"}
                </strong>
              </li>
            ))}
          </ul>
        </Card>
        <div className="check-details">
          <span><Clock3 size={15} aria-hidden />{updated
            ? <>Last check <time dateTime={new Date(updated).toISOString()}>{new Date(updated).toLocaleTimeString()}</time></>
            : "First check in progress"}</span>
          <span>Refreshes every 30 seconds</span>
        </div>
        <p className="status-scope">These checks cover gateway readiness. Individual models and running jobs are monitored in Console.</p>
      </main>
    </div>
  );
}
