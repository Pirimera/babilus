import { Button, Input } from "@publikit/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { Session } from "./api";
import {
  admin,
  Choice,
  DetailsArea,
  Empty,
  Filter,
  Inspect,
  List,
  Panel,
  Readout,
  Refresh,
  resultCount,
  Status,
  segment,
  useAction,
  useData,
} from "./controls";

type Props = { session: Session };
type Local = { id: string; name: string; publisher: string; kind: string; license: string; registered: boolean };
type Cloud = {
  id: string;
  registered: boolean;
  listed: boolean | null;
  retirement: { retires_on: string | null } | null;
};
type Catalog = {
  local: Local[];
  providers: { id: string; display_name: string; key_status: string; source: string; models: Cloud[] }[];
};
type Model = { id: string; type: string; version: string; status: string };
type Provider = {
  id: string;
  display_name: string;
  key_status: string;
  tier: string;
  model_ids: string[];
  capabilities: string[];
  default_model: string;
};
type Target = { provider: string; model: string };
type Route = Target & {
  id: string;
  task: string;
  slot: string;
  key_status: string;
  mode: string;
  successor: Target | null;
  retirement: { retires_on: string | null } | null;
};
type Routes = { revision: string; device_profile: string; routes: Route[] };
const catalogPath = admin + "catalog/models",
  routesPath = admin + "cloud/routes";

export function Models({ session }: Props) {
  const registry = useData<{ models: Model[] }>(admin + "models");
  const catalog = useData<Catalog>(catalogPath);
  const [term, set] = useState("");
  const reload = useAction(session, () => void catalog.refetch());
  const matches = (...args: string[]) => args.join(" ").toLowerCase().includes(term.trim().toLowerCase());
  return (
    <>
      <div className="view-head">
        <h2>Model catalog</h2>
        <div className="actions">
          <Filter value={term} set={set} label="Find a model" />
          {session.user.role !== "viewer" && (
            <Button
              disabled={reload.busy}
              onClick={() =>
                reload.ask({
                  method: "POST",
                  path: admin + "catalog/refresh",
                  title: "Refresh model catalog?",
                  action: "Fetch catalogs",
                  note: "Contacts configured providers. Retirement rules may automatically switch active routes after the refresh.",
                })
              }
            >
              Sync providers
            </Button>
          )}
        </div>
      </div>
      {reload.confirm}
      <Panel title="Registered models" action={<Refresh query={registry} />}>
        <Readout query={registry}>
          {({ models }) => (
            <List
              label="Registry"
              columns={["Model", "Type", "Version", "Status"]}
              rows={models
                .filter((m) => matches(m.id, m.type, m.version, m.status))
                .map((m) => ({ id: m.id, cells: [m.id, m.type, m.version, <Status value={m.status} />] }))}
            />
          )}
        </Readout>
      </Panel>
      <Readout query={catalog}>
        {({ local, providers }) => (
          <>
            <Panel
              title="Local catalog"
              action={
                <a className="sub-link" href="#hub">
                  Open model hub
                </a>
              }
            >
              <List
                label="Local models"
                columns={["Model", "Publisher", "Type", "License", "Registration", "Source"]}
                rows={local
                  .filter((m) => matches(m.name, m.id, m.publisher, m.kind, m.license))
                  .map((m) => ({
                    id: m.id,
                    cells: [
                      m.name || m.id,
                      m.publisher,
                      m.kind,
                      m.license,
                      <Status value={m.registered ? "registered" : "available"} />,
                      <Inspect value={m} />,
                    ],
                  }))}
              />
            </Panel>
            <Panel
              title="Provider catalogs"
              action={
                <a href="#providers" className="sub-link">
                  Manage providers
                </a>
              }
            >
              {!providers.length && <Empty>No provider catalogs available.</Empty>}
              {providers.map((p) => {
                const visible = p.models.filter((m) => matches(m.id, p.id, p.display_name));
                return (
                  <details key={p.id} className="inspect" open={!!term}>
                    <summary>
                      {p.display_name || p.id} · {resultCount(visible.length, p.models.length, "model")} · {p.source}
                    </summary>
                    <List
                      label={p.id}
                      columns={["Model", "Listed", "Registered", "Retirement", "Usage"]}
                      rows={visible.map((m) => ({
                        id: m.id,
                        cells: [
                          m.id,
                          m.listed == null ? "Unknown" : m.listed ? "Yes" : "No",
                          m.registered ? "Yes" : "No",
                          m.retirement?.retires_on,
                          <Inspect value={m} />,
                        ],
                      }))}
                    />
                  </details>
                );
              })}
            </Panel>
          </>
        )}
      </Readout>
    </>
  );
}

function RouteEditor({
  session,
  route,
  revision,
  providers,
  close,
}: Props & { route: Route; revision: string; providers: Provider[]; close: (saved: boolean) => void }) {
  const [primary, set] = useState<Target>({ provider: route.provider, model: route.model });
  const [mode, change] = useState(route.mode);
  const [next, pick] = useState<Target>(route.successor ?? { provider: "", model: "" });
  const save = useAction(session, () => close(true));
  function fields(label: string, target: Target, update: (t: Target) => void) {
    const choices = providers.filter((p) => p.tier === "cloud");
    const models = choices.find((p) => p.id === target.provider)?.model_ids ?? [];
    return (
      <div className="actions">
        <span>{label}</span>
        <Choice
          label={label + " provider"}
          value={target.provider}
          values={choices.map((p) => p.id)}
          onChange={(provider) => update({ provider, model: "" })}
        />
        <Choice
          label={label + " model"}
          value={target.model}
          values={models}
          onChange={(model) => update({ ...target, model })}
        />
      </div>
    );
  }
  const body = { revision, ...primary, mode, successor: mode === "successor" ? next : null };
  return (
    <Panel title={"Edit route · " + route.task + " / " + route.slot}>
      {fields("Primary", primary, set)}
      <div className="actions">
        On retirement{" "}
        <Choice label="Retirement mode" value={mode} onChange={change} values={["notify", "successor", "newest"]} />
      </div>
      {mode === "successor" && fields("Successor", next, pick)}
      <div className="actions">
        <Button
          disabled={save.busy || !primary.model || !revision || (mode === "successor" && !next.model)}
          onClick={() =>
            save.ask({
              method: "PUT",
              path: routesPath + "/" + segment(route.id),
              body,
              title: "Update " + route.task + " / " + route.slot + "?",
              action: "Update route",
              note: (
                <>
                  <p>
                    Changes the platform route. A new target receives a synthetic trial request. Automatic modes can
                    switch providers or models at retirement.
                  </p>
                  <Inspect value={body} label="Review route" />
                </>
              ),
            })
          }
        >
          Save route
        </Button>
        <Button variant="outline" disabled={save.busy} onClick={() => close(false)}>
          Close
        </Button>
      </div>
      {save.confirm}
    </Panel>
  );
}

function Retirement({ session, providers }: Props & { providers: Provider[] }) {
  const [provider, set] = useState("");
  const [model, choose] = useState("");
  const [date, change] = useState("");
  const client = useQueryClient();
  const edit = useAction(session, () => {
    void client.invalidateQueries({ queryKey: ["console", routesPath] });
    void client.invalidateQueries({ queryKey: ["console", catalogPath] });
  });
  return (
    <Panel title="Manual retirement date">
      <p className="subtle">Leave the date blank to remove a manual override.</p>
      <div className="actions">
        <Choice
          label="Cloud provider"
          values={providers.filter((p) => p.tier === "cloud").map((p) => p.id)}
          value={provider}
          onChange={(id) => {
            set(id);
            choose("");
          }}
        />
        <Choice
          label="Cloud model"
          values={providers.find((p) => p.id === provider)?.model_ids ?? []}
          value={model}
          onChange={choose}
        />
        <Input type="date" aria-label="Retires on" value={date} onChange={(e) => change(e.target.value)} />
        <Button
          disabled={edit.busy || !model}
          onClick={() =>
            edit.ask({
              path: admin + "cloud/retirements",
              method: "PUT",
              body: { provider, model, retires_on: date || null },
              title: "Change retirement for " + provider + " / " + model + "?",
              action: "Confirm date",
              note: date
                ? "Retires on " + date + ". Automatic route changes may follow."
                : "Remove the manual retirement date.",
            })
          }
        >
          {date ? "Set date" : "Clear override"}
        </Button>
      </div>
      {edit.confirm}
    </Panel>
  );
}

export function Providers({ session }: Props) {
  const providers = useData<{ providers: Provider[] }>(admin + "providers");
  const routes = useData<Routes>(routesPath);
  const [picked, select] = useState<{ route: Route; revision: string }>();
  const [term, search] = useState("");
  const matches = (...parts: string[]) => parts.join(" ").toLowerCase().includes(term.trim().toLowerCase());
  const catalog = useData<Catalog>(catalogPath, undefined, session.user.role === "admin");
  const edit =
    session.user.role === "admin" &&
    providers.data?.providers.map((provider) => {
      const models = catalog.data?.providers.find((p) => p.id === provider.id)?.models ?? [];
      const listed = models.filter((m) => m.listed === true).map((m) => m.id);
      return { ...provider, model_ids: Array.from(new Set([...listed, ...provider.model_ids])) };
    });
  return (
    <>
      <div className="view-head">
        <h2>Providers</h2>
        <div className="actions">
          <Filter label="Find provider, model or task" value={term} set={search} />
          <Refresh query={providers} />
        </div>
      </div>
      <Panel title="Connections">
        <Readout query={providers}>
          {(data) => (
            <List
              label="Provider connections"
              columns={["Provider", "Tier", "Key", "Default model", "Models", "Tasks"]}
              rows={data.providers.filter((p) =>
                matches(p.id, p.display_name, p.tier, p.default_model, p.key_status, ...p.model_ids, ...p.capabilities),
              ).map((p) => ({
                id: p.id,
                cells: [
                  p.display_name || p.id,
                  p.tier,
                  <Status value={p.key_status ?? "n/a"} />,
                  p.default_model,
                  p.model_ids.length,
                  <Inspect value={p.capabilities} />,
                ],
              }))}
            />
          )}
        </Readout>
      </Panel>
      {picked && edit && (
        <DetailsArea>
          <RouteEditor
            session={session}
            {...picked}
            providers={edit}
            close={(saved) => {
              select(undefined);
              if (saved) void routes.refetch();
            }}
          />
        </DetailsArea>
      )}
      <Panel title="Cloud routes" action={<Refresh query={routes} />}>
        <Readout query={routes}>
          {({ routes, revision }) => (
            <List
              label="Cloud routes"
              columns={["Task", "Provider", "Model", "Key", "Retirement", "Mode", "Configuration", "Action"]}
              rows={routes.filter((route) =>
                matches(route.task, route.slot, route.provider, route.model, route.key_status, route.mode,
                  providers.data?.providers.find((p) => p.id === route.provider)?.display_name ?? ""),
              ).map((route) => ({
                id: route.id,
                cells: [
                  <>
                    {route.task}
                    <small>{route.slot}</small>
                  </>,
                  route.provider,
                  route.model,
                  <Status value={route.key_status} />,
                  route.retirement?.retires_on,
                  route.mode,
                  <Inspect value={route} />,
                  edit ? (
                    <Button disabled={!!picked} variant="outline" size="sm" onClick={() => select({ route, revision })}>
                      Edit
                    </Button>
                  ) : null,
                ],
              }))}
            />
          )}
        </Readout>
      </Panel>
      {edit && <Retirement providers={edit} session={session} />}
    </>
  );
}
