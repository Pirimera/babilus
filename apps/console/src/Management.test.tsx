import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { App } from "./App";
import { PLAYGROUND, type Role } from "./api";

type Call = { method: string; path: string; body?: unknown; headers: Record<string, string> };
const csrf = "test-csrf";
const user = { id: "1", username: "test-admin" };
const empty = () => new Response(null, { status: 204 });
const key = "/v1/admin/tenants/news/policy";
const tenant = { tenant_id: "news", display_name: "Newsroom", enabled: true };
const tenants = { tenants: [tenant, { tenant_id: PLAYGROUND }] };
const usage = { tenant_id: "news", date: "2026-01-01", request_count: 89, cloud_tokens: 0, gpu_seconds: 32 };
const service = { concurrency: 2, default_concurrency: 1, min_concurrency: 1, max_concurrency: 4, source: "file" };
const health = {
  maintenance_mode: false,
  failed_jobs: [{ job_type: "example", job_id: "job-1", tenant_id: "news", error: "unavailable" }],
};

function open(page: string, role: Role, fixtures: Record<string, object | (() => Response)> = {}) {
  const client = new QueryClient();
  const calls: Call[] = [];
  const replies: Record<string, object | (() => Response)> = {
    "GET /v1/console/session": { user: { ...user, role }, csrf_token: csrf },
    "GET /ready": { ready: true, dependencies: {} },
    "GET /v1/admin/health/detail": health,
    "GET /v1/admin/job-consumer": service,
    "GET /v1/admin/tenants": tenants,
    "GET /v1/admin/usage?tenant_id=news": usage,
    ...fixtures,
  };
  vi.stubGlobal("fetch", async (path: string, options: RequestInit = {}) => {
    const method = options.method ?? "GET";
    calls.push({
      method,
      path,
      headers: options.headers as Record<string, string>,
      body: options.body ? JSON.parse(String(options.body)) : undefined,
    });
    const reply = replies[method + " " + path];
    if (!reply) throw new Error("Unexpected request to " + path);
    return typeof reply === "function" ? reply() : Response.json(reply);
  });
  window.history.replaceState(null, "", "/#" + page);
  const view = render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );
  return { client, calls, view, writes: () => calls.filter((call) => call.method !== "GET") };
}
const press = async (name: string) => fireEvent.click(await screen.findByRole("button", { name }));
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

it.each(["users", "applications", "audit", "logs", "playground", "studio", "evaluate"])(
  "does not read restricted %s on a viewer deep link",
  async (page) => {
    const { calls } = open(page, "viewer");
    await screen.findByText("Gateway is ready");
    expect(
      calls.every(
        (c) => c.method === "GET" && ["/ready", "/v1/admin/health/detail", "/v1/console/session"].includes(c.path),
      ),
    ).toBe(true);
    expect(screen.queryByRole("link", { name: "Console users" })).toBeNull();
  },
);

it("uses the signed-in role in the page finder and switches themes", async () => {
  const { calls } = open("overview", "viewer");
  await screen.findByText("Gateway is ready");
  await press("Use dark theme");
  expect(document.documentElement.classList.contains("dark")).toBe(true);
  await press("Use light theme");
  expect(document.documentElement.classList.contains("dark")).toBe(false);
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  const dialog = await screen.findByRole("dialog");
  change("Find a page", "users");
  expect(within(dialog).getByText("No matching pages.")).toBeTruthy();
  change("Find a page", "job");
  expect(within(dialog).getByRole("link", { name: /Jobs/ }).getAttribute("href")).toBe("#jobs");
  expect(calls.some((c) => c.path.includes("/users"))).toBe(false);
});

it("shows workspace usage without requesting policy for an operator", async () => {
  const { calls } = open("workspaces", "operator");
  await press("View usage");
  await screen.findByText("89");
  expect(screen.queryByText(PLAYGROUND)).toBeNull();
  expect(calls.some((c) => c.path === key)).toBe(false);
});

it("preserves credentials off screen and submits the exact reviewed policy revision", async () => {
  const policy = {
    ...tenant,
    features: { text: true, "mcp.outgoing": false },
    models: { text: "local" },
    auth: { api_key_hash: "synthetic-digest" },
    quota: { daily_requests: 43 },
  };
  const { writes } = open("workspaces", "admin", {
    ["GET " + key]: () => Response.json(policy, { headers: { ETag: '"12"' } }),
    ["PUT " + key]: () => Response.json({ detail: { error: { code: "POLICY_REVISION_CONFLICT" } } }, { status: 412 }),
  });
  await press("Usage & policy");
  await screen.findByLabelText("Display name");
  change("Display name", "New name");
  await press("Save policy");
  expect(writes()).toHaveLength(0);
  expect(document.body.textContent).not.toContain("synthetic-digest");
  expect((screen.getByLabelText("Advanced policy") as HTMLTextAreaElement).value).not.toContain("synthetic-digest");
  await press("Confirm policy");
  await screen.findByText(/newer revision/);
  expect(writes()).toEqual([
    {
      method: "PUT",
      path: key,
      headers: expect.objectContaining({ "If-Match": '"12"', "X-CSRF-Token": csrf }),
      body: { ...policy, display_name: "New name" },
    },
  ]);
});

it("blocks a synced workspace without a readable revision", async () => {
  const { writes } = open("workspaces", "admin", { ["GET " + key]: tenant });
  await press("Usage & policy");
  await screen.findByText(/Saving is disabled/);
  expect(screen.queryByRole("button", { name: "Save policy" })).toBeNull();
  expect(writes()).toHaveLength(0);
});

it("checks a new workspace again at confirmation and never overwrites a concurrent creation", async () => {
  let reads = 0;
  const { writes } = open("workspaces", "admin", {
    ["GET " + key]: () => Response.json(++reads === 1 ? { tenant_id: "news", status: "not_synced" } : tenant),
  });
  await press("Usage & policy");
  await press("Create workspace");
  await press("Confirm policy");
  await screen.findByText(/newer revision/);
  expect(reads).toBe(2);
  expect(writes()).toHaveLength(0);
});

it("keeps requeue explicit and uses the original callback secret", async () => {
  const { writes } = open("jobs", "operator", { "POST /v1/admin/jobs/job-1/requeue": {} });
  await press("Requeue");
  await screen.findByText(/second notification/);
  await press("Cancel");
  expect(writes()).toHaveLength(0);
  await press("Requeue");
  await press("Requeue job");
  await screen.findByText("Request completed.");
  expect(writes()).toEqual([
    { method: "POST", path: "/v1/admin/jobs/job-1/requeue", headers: { "X-CSRF-Token": csrf }, body: undefined },
  ]);
});

it("respects the active concurrency bounds", async () => {
  const { writes } = open("jobs", "operator", { "PUT /v1/admin/job-consumer": service });
  await screen.findByLabelText("Concurrent jobs");
  change("Concurrent jobs", "5");
  expect(screen.getByRole("button", { name: "Change limit" })).toHaveProperty("disabled", true);
  change("Concurrent jobs", "4");
  await press("Change limit");
  await press("Apply limit");
  await waitFor(() => expect(writes()[0]?.body).toEqual({ concurrency: 4 }));
});

it("lets viewers inspect maintenance and job data without controls", async () => {
  open("system", "viewer");
  await screen.findByText("Maintenance");
  expect(screen.queryByRole("button", { name: /maintenance/i })).toBeNull();
  expect(screen.queryByText("Drain queue")).toBeNull();
});

it("requires a matching password and a fresh code, then clears the submitted fields", async () => {
  const { writes, client } = open("account", "viewer", { "PUT /v1/console/password": empty });
  await screen.findByLabelText("Current password");
  const input = (name: string, value: string) => fireEvent.input(screen.getByLabelText(name), { target: { value } });
  input("Current password", "synthetic current phrase");
  input("New password", "synthetic replacement phrase");
  input("Confirm password", "different");
  input("Authenticator code", "123456");
  await press("Change password");
  await screen.findByText("The passwords do not match.");
  expect(writes()).toHaveLength(0);
  input("Confirm password", "synthetic replacement phrase");
  await press("Change password");
  await screen.findByText("Password changed.");
  expect(writes()).toEqual([
    {
      method: "PUT",
      path: "/v1/console/password",
      headers: expect.objectContaining({ "X-CSRF-Token": csrf }),
      body: {
        current_password: "synthetic current phrase",
        new_password: "synthetic replacement phrase",
        code: "123456",
      },
    },
  ]);
  expect(screen.getByLabelText("Current password")).toHaveProperty("value", "");
  expect(client.getMutationCache().getAll()).toHaveLength(0);
});

it("keeps maintenance changes behind confirmation", async () => {
  const { writes } = open("system", "operator", { "POST /v1/admin/maintenance/enable": { enabled: true } });
  await press("Enable maintenance");
  expect(writes()).toHaveLength(0);
  const ask = await screen.findByRole("region", { name: "Enter maintenance?" });
  fireEvent.click(within(ask).getByRole("button", { name: "Enable maintenance" }));
  await waitFor(() => expect(writes()[0]?.body).toEqual({ enabled: true }));
});

it("discards setup links without persisting them in the query cache or location", async () => {
  const { client, writes } = open("users", "admin", {
    "GET /v1/console/users": { users: [] },
    "POST /v1/console/users": {
      setup_token: "one-use-secret",
      user: { username: "tester" },
      expires_at: "2027-01-01T00:00:00Z",
    },
  });
  await screen.findByLabelText("Username");
  change("Username", "tester");
  await press("Create setup link");
  await press("Create user");
  const field = (await screen.findByLabelText("One-time setup link")) as HTMLInputElement;
  expect(field.value).toBe(window.location.origin + "/#setup=one-use-secret");
  expect(writes()[0]?.body).toEqual({ username: "tester", role: "viewer" });
  await press("Hide setup link");
  expect(screen.queryByLabelText("One-time setup link")).toBeNull();
  expect(window.location.href).not.toContain("one-use-secret");
  expect(
    JSON.stringify(
      client
        .getMutationCache()
        .getAll()
        .map((m) => m.state),
    ),
  ).not.toContain("one-use-secret");
});

it("requires license acceptance and confirmation before installing a specific file", async () => {
  const model = {
    id: "sample/model",
    compatibility: { status: "compatible", reasons: [] },
    format: "gguf",
    license: "Demo",
  };
  const { writes } = open("hub", "admin", {
    "GET /v1/admin/hub/server": { state: "stopped", models: [] },
    "GET /v1/admin/hub/installs": { installs: [] },
    "GET /v1/admin/hub/models": { models: [model], hardware: { label: "Example" } },
    "GET /v1/admin/hub/models/sample/model": {
      model: { ...model, variants: [{ file: "a.gguf", installable: true, engine: "ollama", reasons: [] }] },
    },
    "POST /v1/admin/hub/installs": {},
  });
  await press("Review files");
  expect(await screen.findByRole("button", { name: "Install" })).toHaveProperty("disabled", true);
  fireEvent.click(screen.getByRole("checkbox", { name: /accept the license/ }));
  await press("Install");
  expect(writes()).toHaveLength(0);
  await press("Download weights");
  await waitFor(() =>
    expect(writes()[0]?.body).toEqual({ repository: model.id, file: "a.gguf", accept_license: true }),
  );
});

it("renders routes and cloud models without retirement notices", async () => {
  const model = { id: "model-a", registered: true, listed: true, retirement: null };
  open("providers", "admin", {
    "GET /v1/admin/catalog/models": { local: [], providers: [{ id: "example", models: [model] }] },
    "GET /v1/admin/providers": {
      providers: [{ id: "example", tier: "cloud", model_ids: [], capabilities: ["text"], key_status: "configured" }],
    },
    "GET /v1/admin/cloud/routes": {
      revision: "v",
      routes: [
        {
          id: "rewrite.primary",
          provider: "example",
          model: "model-a",
          task: "rewrite",
          slot: "primary",
          retirement: null,
          key_status: "configured",
          mode: "notify",
          successor: null,
        },
      ],
    },
  });
  await screen.findByText("model-a");
  change("Find provider, model or task", "MISSING");
  expect(screen.queryByText("model-a")).toBeNull();
  change("Find provider, model or task", "rewrite");
  await press("Edit");
  expect(screen.getByText("Edit route · rewrite / primary")).toBeTruthy();
});

it("retains prompt overrides and submits a revisioned prompt change", async () => {
  const path = "/v1/admin/prompts/catalog";
  const original = { instruction: "Improve text", style: "formal", tone: null, locale_overrides: { tr: "Düzenle" } };
  const { writes } = open("prompts", "admin", {
    ["GET " + path]: { revision: "v1", text_label: "Text", supported_locales: ["tr"], tasks: { rewrite: original } },
    ["PUT " + path]: {},
  });
  await screen.findByLabelText("Default instruction");
  change("Default instruction", "Review sample");
  await press("Save prompt");
  await press("Update prompt");
  await waitFor(() =>
    expect(writes()[0]?.body).toEqual({
      revision: "v1",
      text_label: "Text",
      tasks: { rewrite: { ...original, instruction: "Review sample" } },
    }),
  );
});

it("waits for explicit approval to replace a voice catalog", async () => {
  const path = "/v1/admin/voice/catalog";
  const { writes } = open("voices", "admin", {
    ["GET " + path]: { revision: "v1", profiles: [], supported_locales: ["tr"] },
    ["PUT " + path]: {},
  });
  await press("Add voice");
  change("Name", "Sample");
  await press("Save profiles");
  expect(writes()).toHaveLength(0);
  const confirmation = screen.getByRole("region", { name: "Replace platform voice profiles?" });
  fireEvent.click(within(confirmation).getByRole("button", { name: "Save profiles" }));
  await waitFor(() =>
    expect(writes()[0]?.body).toEqual({ revision: "v1", profiles: [{ name: "Sample", locale: "tr" }] }),
  );
});

it("sends only the selected route and revision", async () => {
  const { writes } = open("routing", "admin", {
    "GET /v1/admin/routing/catalog": {
      revision: "revision-a",
      device_profile: "device",
      sync_tasks: {
        rewrite: {
          default_max_ms: 400,
          endpoint: "POST /sample",
          stream: false,
          primary: { tier: "local", model: "demo" },
          model: null,
        },
      },
      async_tasks: {},
    },
    "PUT /v1/admin/routing/catalog": {},
  });
  await press("Edit");
  change("Timeout in milliseconds", "600");
  expect(screen.getByRole("button", { name: "Edit" })).toHaveProperty("disabled", true);
  await press("Discard changes");
  expect(screen.getByLabelText("Timeout in milliseconds")).toHaveProperty("value", "400");
  expect(writes()).toHaveLength(0);
  change("Timeout in milliseconds", "600");
  await press("Save route");
  await press("Update routing");
  await waitFor(() =>
    expect(writes()[0]?.body).toEqual({ revision: "revision-a", sync_tasks: { rewrite: { default_max_ms: 600 } } }),
  );
});

it("separates a playground sample from workspace policy", async () => {
  const { writes } = open("playground", "operator", {
    "POST /v1/admin/playground/text/rewrite": { output: "Edited sample", source: "local", usage: {} },
  });
  await screen.findByLabelText("Sample text");
  change("Sample text", "Synthetic input");
  await press("Run task");
  await screen.findByText("Edited sample");
  expect(writes()[0]?.body).toEqual({ input: "Synthetic input", options: {}, locale: "tr" });
});

it("shows operators the audit history without a CSV export", async () => {
  open("audit", "operator", { "GET /v1/admin/audit?limit=100": { items: [] } });
  await screen.findByText("No results.");
  expect(screen.queryByRole("link", { name: /Export filtered/ })).toBeNull();
});

it("reuses the selected audit filters", async () => {
  open("audit", "admin", {
    "GET /v1/admin/audit?limit=100": { items: [] },
    "GET /v1/admin/audit?actor=casey&limit=100": { items: [] },
  });
  await screen.findByLabelText("Actor");
  change("Actor", "casey");
  expect(screen.queryByRole("link", { name: /Export filtered/ })).toBeNull();
  await press("Apply filters");
  expect(screen.getByRole("link", { name: /Export filtered/ }).getAttribute("href")).toBe(
    "/v1/admin/audit/export?actor=casey&limit=100",
  );
  await press("Clear");
  expect(screen.getByRole("link", { name: /Export filtered/ }).getAttribute("href")).toBe(
    "/v1/admin/audit/export?limit=100",
  );
});

it.each([
  ["unavailable", /Service logs are disabled/],
  ["docker_error", /Cannot reach the log relay/],
  ["not_found", /No services available/],
] as const)("avoids history and stream requests for %s services", async (status, message) => {
  const { calls } = open("logs", "operator", {
    "GET /v1/admin/logs/services": { services: [{ service: "gateway", status }] },
  });
  await screen.findByText(message);
  expect(screen.queryByRole("combobox", { name: "Select service" })).toBeNull();
  expect(calls.filter((c) => c.path.includes("/logs/")).map((c) => c.path)).toEqual(["/v1/admin/logs/services"]);
});

it("stops the service stream on unmount and treats log lines as text", async () => {
  const stop = vi.fn();
  let message: ((v: { data: string }) => void) | undefined;
  let disconnect: () => void = () => {};
  vi.stubGlobal(
    "EventSource",
    class {
      set onmessage(fn: typeof message) {
        message = fn;
      }
      set onerror(fn: () => void) {
        disconnect = fn;
      }
      close = stop;
    },
  );
  const { view } = open("logs", "operator", {
    "GET /v1/admin/logs/services": {
      services: [{ service: "inactive", status: "not_found" }, { service: "worker", status: "running" }],
    },
    "GET /v1/admin/logs/worker?tail=100": { lines: [] },
  });
  fireEvent.click(await screen.findByRole("combobox", { name: "Select service" }));
  const option = await screen.findByRole("option", { hidden: true });
  expect(option.textContent).toBe("worker");
  fireEvent.click(option);
  await press("Follow live");
  message?.({ data: JSON.stringify({ line: "<b>sample</b>" }) });
  await screen.findByText("<b>sample</b>");
  const stale = message;
  disconnect();
  await screen.findByText(/The stream stopped/);
  await press("Reconnect");
  expect(stop).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("<b>sample</b>")).toBeNull();
  stale?.({ data: JSON.stringify({ line: "stale" }) });
  message?.({ data: JSON.stringify({ line: "reconnected" }) });
  await screen.findByText("reconnected");
  expect(screen.queryByText(/stale/)).toBeNull();
  message?.({ data: "invalid" });
  await screen.findByText(/The stream stopped/);
  await press("Reconnect");
  view.unmount();
  expect(stop).toHaveBeenCalledTimes(3);
});

it("filters recent jobs and failures by status and reason without requeueing", async () => {
  const id = "a-long-unique-job-identifier";
  const { writes } = open("jobs/failed", "operator", {
    "GET /v1/admin/health/detail": {
      ...health,
      recent_jobs: [{ job_id: id, job_type: "video", tenant_id: "demo", status: "completed" }],
    },
  });
  await screen.findByText("No matching jobs.");
  expect(screen.queryByText(id)).toBeNull();
  change("Find job, task, workspace or error", "other");
  expect(screen.queryByText("Requeue")).toBeNull();
  change("Find job, task, workspace or error", "Unavailable");
  await screen.findByText("Requeue");
  await press("Clear filters");
  await screen.findByText(id);
  expect(window.location.hash).toBe("#jobs");
  fireEvent.click(screen.getByRole("combobox", { name: "Job status" }));
  fireEvent.click(await screen.findByRole("option", { name: "completed", hidden: true }));
  expect(screen.queryByText("Requeue")).toBeNull();
  expect(writes()).toHaveLength(0);
});

it("lets the keyboard cancel a recovery before sending anything", async () => {
  const { writes } = open("jobs", "operator");
  await press("Requeue");
  const heading = await screen.findByRole("heading", { name: "Requeue example?" });
  expect(document.activeElement).toBe(heading);
  fireEvent.keyDown(heading, { key: "Escape" });
  expect(screen.queryByText("Requeue job")).toBeNull();
  expect(writes()).toHaveLength(0);
});

it("searches people by role and status without editing their access", async () => {
  const { writes } = open("users", "admin", {
    "GET /v1/console/users": { users: [
      { ...user, role: "admin", status: "active" },
      { id: "2", username: "reader", role: "viewer", status: "disabled" },
    ] },
  });
  await screen.findByText("reader");
  const label = "Find user, role or status";
  change(label, "operator");
  await screen.findByText("No matching users.");
  change(label, "DISABLED");
  await screen.findByText("reader");
  change(label, "admin");
  expect(screen.queryByText("reader")).toBeNull();
  expect(writes()).toHaveLength(0);
});

it("distinguishes maintenance from accepting work and highlights unhealthy probes", async () => {
  open("overview", "viewer", {
    "GET /ready": { ready: true, maintenance_mode: true, dependencies: {} },
    "GET /v1/admin/health/detail": { workers: { text: "ok", vision: "error" } },
  });
  await screen.findByText("Maintenance mode is on");
  await screen.findByText("Check worker probes");
  expect(screen.queryByText("Gateway is ready")).toBeNull();
  expect(screen.getByRole("link", { name: /Failed jobs/ }).getAttribute("href")).toBe("#jobs/failed");
});

it("clears the saved preview when the workspace changes, before a new request", async () => {
  const { calls } = open("prompts", "viewer", {
    "GET /v1/admin/prompts/catalog": {
      revision: "revision-a", tasks: { rewrite: { instruction: "Review" } }, supported_locales: [], text_label: "Text",
    },
    "GET /v1/admin/prompts/effective?task=rewrite&locale=en": { prompt_preview: "Saved preview" },
  });
  await press("Preview saved settings");
  await screen.findByText("Saved preview");
  change("Optional workspace", "different");
  expect(screen.queryByText("Saved preview")).toBeNull();
  expect(calls.filter((c) => c.path.includes("/effective?"))).toHaveLength(1);
});

it("persists the rail layout but keeps the current role in control of the menu", async () => {
  const { view } = open("overview", "admin");
  await press("Collapse navigation");
  expect(localStorage.getItem("console.navigation")).toBe("compact");
  view.unmount();
  open("overview", "viewer");
  await press("Expand navigation");
  expect(localStorage.getItem("console.navigation")).toBe("expanded");
  expect(screen.queryByRole("link", { name: "Console users" })).toBeNull();
  localStorage.removeItem("console.navigation");
});

it("reports tunnel checks, active GPU locks, individual VRAM and uptime without showing raw lock tokens", async () => {
  open("system", "viewer", {
    "GET /v1/admin/health/detail": {
      gpu_mutex: { A: "12345678-private" },
      tunnel: { available: true, status: "degraded", process_running: true, credentials_present: false, config_present: true },
      host: { uptime_seconds: 91000, gpu_vram: { devices: [{ name: "card0", percent: 45 }] } },
    },
  });
  await screen.findByText("12345678");
  expect(screen.queryByText(/-private/)).toBeNull();
  expect(screen.getByText("Credentials")).toBeTruthy();
  expect(screen.getByText("1d 1h 16m")).toBeTruthy();
  expect(screen.getByRole("meter", { name: "VRAM · card0" })).toBeTruthy();
});

it("can export up to 500 applied audit rows", async () => {
  open("audit", "admin", {
    "GET /v1/admin/audit?limit=100": { items: [] },
    "GET /v1/admin/audit?limit=500": { items: [] },
  });
  fireEvent.change(await screen.findByLabelText("Event limit"), { target: { value: "500" } });
  expect(screen.queryByText("Export filtered CSV")).toBeNull();
  await press("Apply filters");
  expect((await screen.findByText("Export filtered CSV")).getAttribute("href")).toBe("/v1/admin/audit/export?limit=500");
});

it("reviews a previous cloud model and preserves only the approved successor fields", async () => {
  const path = "/v1/admin/cloud/routes";
  const { writes } = open("providers", "admin", {
    "GET /v1/admin/providers": { providers: [
      { id: "cloud", key_status: "configured", tier: "cloud", model_ids: ["one", "two", "three"], capabilities: [] },
    ] },
    "GET /v1/admin/catalog/models": { providers: [] },
    ["GET " + path]: { revision: "rev", routes: [{
      id: "primary", provider: "cloud", task: "rewrite", slot: "primary", model: "two", mode: "newest",
      key_status: "configured", previous: { provider: "cloud", model: "one" },
      successor: { provider: "cloud", model: "three", eligible: false },
      retirement: { confirmed: true, retires_on: "2030-02-05", days_left: 12 },
    }] },
    ["PUT " + path + "/primary"]: {},
  });
  await screen.findByText("Cloud routes need attention");
  await press("Edit");
  await press("Use previous model · cloud / one");
  await press("Save route");
  expect(writes()).toHaveLength(0);
  await press("Update route");
  await waitFor(() => expect(writes()).toHaveLength(1));
  expect(writes()[0]?.body).toEqual({ revision: "rev", mode: "successor", provider: "cloud", model: "one",
    successor: { provider: "cloud", model: "three" } });
});

it("shows urgent cloud route changes to administrators on Overview", async () => {
  open("overview", "admin", {
    "GET /v1/admin/cloud/routes": { revision: "rev", routes: [
      { id: "text", task: null, model: "legacy", listed: false, provider: "cloud", key_status: "configured" },
      { id: "other", model: "covered", listed: false, mode: "successor", successor: { eligible: true }, key_status: "configured" },
    ] },
  });
  expect((await screen.findByRole("link", { name: "Review cloud routes" })).getAttribute("href")).toBe("#providers");
  expect(screen.getByText(/legacy · Unlisted/)).toBeTruthy();
  expect(screen.queryByText(/covered/)).toBeNull();
});

it("clears a successor promoted to the device default before confirming the route", async () => {
  open("providers", "admin", {
    "GET /v1/admin/providers": { providers: [
      { id: "cloud", tier: "cloud", key_status: "configured", model_ids: ["old", "new"], capabilities: [] },
    ] },
    "GET /v1/admin/catalog/models": { providers: [] },
    "GET /v1/admin/cloud/routes": { revision: "rev", routes: [{
      id: "device", task: null, slot: "primary", provider: "cloud", model: "old", mode: "successor",
      newer: "new", successor: { provider: "cloud", model: "new" }, key_status: "configured",
    }] },
  });
  await press("Edit");
  await press("Use newer model · new");
  expect(screen.queryByText("Clear successor")).toBeNull();
  await press("Save route");
  expect(await screen.findByText("Update Device text default / primary?")).toBeTruthy();
});
