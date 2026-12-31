import { Button, Input } from "@publikit/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { Session } from "./api";
import {
  admin,
  DetailsArea,
  Empty,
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
import { number, size } from "./Overview";

type Props = { session: Session };
type Variant = {
  engine: string;
  file: string;
  size_bytes: number;
  required_memory_bytes: number;
  installable: boolean;
  reasons: string[];
};
type Model = {
  id: string;
  license: string | null;
  downloads: number;
  favorite: boolean;
  task?: string;
  format: string;
  kind?: string;
  recommended?: boolean;
  compatibility: { status: string; reasons: string[]; required_memory_bytes?: number };
  variants?: Variant[];
};
type Search = { models: Model[]; hardware: { label: string; memory_bytes?: number; memory_source?: string; usable_memory_bytes: number; free_disk_bytes: number } };
type Install = {
  id: string;
  repository: string;
  file: string;
  engine: string;
  completed_bytes: number;
  size_bytes: number;
  state: string;
  error?: string;
};
type Server = {
  state: string;
  repository: string | null;
  error?: string;
  models: { repository: string; size_bytes: number; fits: boolean }[];
};
const hub = admin + "hub/";
const installs = hub + "installs",
  server = hub + "server";
function useProgress<T>(path: string, active: (data: T) => boolean) {
  const query = useData<T>(path);
  const running = query.data && active(query.data);
  const { refetch } = query;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void refetch({ cancelRefetch: false }), 5000);
    return () => clearInterval(timer);
  }, [running, refetch]);
  return query;
}

function Downloads({ session }: Props) {
  const client = useQueryClient();
  const items = useProgress<{ installs: Install[] }>(installs, (data) =>
    data.installs.some((v) => v.state === "downloading"),
  );
  const active = items.data?.installs.some((v) => v.state === "downloading");
  useEffect(() => {
    if (active === false) void client.invalidateQueries({ queryKey: ["console", server] });
  }, [active, client]);
  const cancel = useAction(session, () => void items.refetch());
  return (
    <Panel title="Downloads" action={<Refresh query={items} />}>
      {cancel.confirm}
      <p className="subtle">
        Installation downloads the weights. Register and route a model separately to use it for requests.
      </p>
      <Readout query={items}>
        {(data) => (
          <List
            label="Downloads"
            columns={["Repository", "Engine", "Progress", "State", "Action"]}
            empty="No downloads."
            rows={data.installs.map((i) => ({
              id: i.id,
              cells: [
                <>
                  {i.repository}
                  <small>{i.file}</small>
                </>,
                i.engine,
                size(i.completed_bytes) + " / " + size(i.size_bytes),
                <>
                  <Status value={i.state} />
                  <small>{i.error}</small>
                </>,
                session.user.role === "admin" && i.state === "downloading" ? (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={cancel.busy}
                    onClick={() =>
                      cancel.ask({
                        method: "DELETE",
                        path: installs + "/" + segment(i.id),
                        title: "Cancel download of " + i.repository + "?",
                        action: "Cancel download",
                        destructive: true,
                        note: "Partial data will remain in the engine.",
                      })
                    }
                  >
                    Cancel download
                  </Button>
                ) : null,
              ],
            }))}
          />
        )}
      </Readout>
    </Panel>
  );
}

function ModelServer({ session }: Props) {
  const status = useProgress<Server>(server, (data) => data.state === "starting");
  const edit = useAction(session, () => void status.refetch());
  function change(repository: string | null) {
    edit.ask({
      method: "PUT",
      path: server,
      body: { repository },
      title: repository ? "Start " + repository + "?" : "Stop model server?",
      action: repository ? "Start server" : "Stop server",
      destructive: true,
      note: repository
        ? "Replaces the current model and unloads idle models. Local text inference on this GPU pauses until the server responds. Routing stays unchanged."
        : "Active requests may fail. Routing stays unchanged.",
    });
  }
  const manage = session.user.role === "admin";
  return (
    <Panel title="Model server" action={<Refresh query={status} />}>
      <Readout query={status}>
        {(data) => (
          <>
            <div className="actions">
              <Status value={data.state} />
              {data.repository} {data.error}
              {manage && data.repository && ["starting", "running"].includes(data.state) && (
                <Button variant="outline" size="sm" disabled={edit.busy} onClick={() => change(null)}>
                  Stop server
                </Button>
              )}
            </div>
            {edit.confirm}
            {data.models.length > 0 && (
              <List
                label="Server models"
                columns={["Model", "Storage", "Memory", "Action"]}
                rows={data.models.map((m) => ({
                  id: m.repository,
                  cells: [
                    m.repository,
                    size(m.size_bytes),
                    m.fits ? "Fits" : "Insufficient",
                    manage ? (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={
                          edit.busy ||
                          !m.fits ||
                          data.state === "starting" ||
                          data.state === "unavailable" ||
                          (data.state === "running" && m.repository === data.repository)
                        }
                        onClick={() => change(m.repository)}
                      >
                        Start
                      </Button>
                    ) : null,
                  ],
                }))}
              />
            )}
          </>
        )}
      </Readout>
    </Panel>
  );
}

function Files({ session, id, close, reload }: Props & { id: string; close: () => void; reload: () => void }) {
  const client = useQueryClient();
  const key = id.split("/").map(segment).join("/");
  const info = useData<{ model: Model }>(hub + "models/" + key);
  const [accepted, check] = useState(false);
  const save = useAction(session, () => {
    check(false);
    void info.refetch();
    reload();
    void client.invalidateQueries({ queryKey: ["console", installs] });
  });
  return (
    <Panel
      title={id}
      action={
        <Button variant="outline" size="sm" disabled={save.busy} onClick={close}>
          Close
        </Button>
      }
    >
      <Readout query={info}>
        {({ model: m }) =>
          m.id !== id ? (
            <Empty>Unexpected repository.</Empty>
          ) : (
            <>
              <div className="actions">
                <Status value={m.compatibility.status} />
                {m.compatibility.reasons.join(", ")}
                {session.user.role !== "viewer" && (
                  <Button
                    size="sm"
                    disabled={save.busy}
                    variant="outline"
                    onClick={() =>
                      save.ask({
                        method: m.favorite ? "DELETE" : "PUT",
                        path: hub + "favorites/" + key,
                        title: m.favorite ? "Remove favorite?" : "Save favorite?",
                        note: id,
                        action: m.favorite ? "Remove" : "Save favorite",
                      })
                    }
                  >
                    {m.favorite ? "Remove favorite" : "Favorite"}
                  </Button>
                )}
              </div>
              <div className="actions">
                <span>License · {m.license ?? "Check repository"}</span>
                <a
                  className="sub-link"
                  target="_blank"
                  rel="noopener noreferrer"
                  href={"https://huggingface.co/" + key}
                >
                  Review repository and license
                </a>
              </div>
              {session.user.role === "admin" && (
                <label>
                  <input
                    type="checkbox"
                    checked={accepted}
                    disabled={save.busy}
                    onChange={(e) => check(e.target.checked)}
                  />{" "}
                  I have reviewed and accept the license for {id}
                </label>
              )}
              {save.confirm}
              <List
                label="Available files"
                columns={["File", "Engine", "Download", "Memory", "Compatibility", "Action"]}
                rows={(m.variants ?? []).map((v) => ({
                  id: v.file,
                  cells: [
                    v.file,
                    v.engine,
                    size(v.size_bytes),
                    size(v.required_memory_bytes),
                    v.reasons.join(", ") || "Ready",
                    session.user.role === "admin" ? (
                      <Button
                        size="sm"
                        disabled={save.busy || !v.installable || !accepted}
                        onClick={() =>
                          save.ask({
                            method: "POST",
                            path: installs,
                            body: { repository: id, file: v.file, accept_license: true },
                            title: "Install " + id + "?",
                            action: "Download weights",
                            note: v.file + " · " + size(v.size_bytes) + " · " + v.engine,
                          })
                        }
                      >
                        Install
                      </Button>
                    ) : null,
                  ],
                }))}
              />
            </>
          )
        }
      </Readout>
    </Panel>
  );
}

export function Hub({ session }: Props) {
  const [term, set] = useState("");
  const [query, search] = useState("");
  const [picked, select] = useState("");
  const [fit, setFit] = useState("All models");
  const list = useData<Search>(hub + "models" + (query ? "?" + params({ query }) : ""));
  return (
    <>
      <div className="view-head">
        <div>
          <h2>Model hub</h2>
          <p className="subtle">
            Search terms are sent to Hugging Face. Clear the search to see favorites and recommendations.
          </p>
        </div>
      </div>
      <form
        className="actions"
        onSubmit={(e) => {
          e.preventDefault();
          select("");
          search(term.trim());
          if (query === term.trim()) void list.refetch();
        }}
      >
        <Input
          type="search"
          aria-label="Search public models"
          placeholder="Publisher or model"
          value={term}
          onChange={(e) => set(e.target.value)}
        />
        <Button type="submit">Search</Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            select("");
            set("");
            search("");
          }}
        >
          Clear
        </Button>
      </form>
      {picked && (
        <DetailsArea key={picked}>
          <Files id={picked} session={session} close={() => select("")} reload={() => void list.refetch()} />
        </DetailsArea>
      )}
      <Readout query={list}>
        {({ models, hardware }) => (
          <Panel title={query ? "Search results" : "Favorites and recommendations"} action={<Refresh query={list} />}>
            <p className="subtle">
              {hardware.label}{hardware.memory_bytes != null && " · " + size(hardware.memory_bytes) + " total memory"}
              {hardware.memory_source && " (" + hardware.memory_source + ")"} · {size(hardware.usable_memory_bytes)} usable memory · {size(hardware.free_disk_bytes)}{" "}
              free disk
            </p>
            <div className="actions" role="group" aria-label="Filter by compatibility">
              {["All models", "Compatible", "Other models"].map((item) => (
                <Button key={item} size="sm" variant={fit === item ? "default" : "outline"}
                  aria-pressed={fit === item} onClick={() => setFit(item)}>{item}</Button>
              ))}
            </div>
            <List
              label="Model hub"
              columns={["Repository", "Format", "Downloads", "License", "Fit", "Files"]}
              rows={models.filter((m) => fit === "All models" ||
                (fit === "Compatible") === (m.compatibility.status === "compatible")).map((m) => ({
                id: m.id,
                cells: [
                  <>
                    {m.favorite ? "★ " : ""}
                    {m.id}
                    <small>{[m.task, m.kind, m.recommended && "Recommended"].filter(Boolean).join(" · ")}</small>
                  </>,
                  m.format,
                  number(m.downloads),
                  m.license,
                  <>
                    <Status value={m.compatibility.status} />
                    {m.compatibility.required_memory_bytes != null && <small>{size(m.compatibility.required_memory_bytes)} required</small>}
                    <small>{m.compatibility.reasons?.map((reason) => reason.replaceAll("_", " ")).join(" · ")}</small>
                  </>,
                  <Button
                    size="sm"
                    variant={picked === m.id ? "default" : "outline"}
                    disabled={!/^[\w.-]+\/[\w.-]+$/.test(m.id) || m.id.split("/").some((x) => x === "." || x === "..")}
                    onClick={() => select(m.id)}
                  >
                    Review files
                  </Button>,
                ],
              }))}
            />
          </Panel>
        )}
      </Readout>
      <Downloads session={session} />
      <ModelServer session={session} />
    </>
  );
}
