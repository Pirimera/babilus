import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, expect, it, vi } from "vitest";

import type { AppAccess, Role } from "./api";
import { App } from "./App";

const ROOT = "/v1/admin/tenants";
const BASE = `${ROOT}/demo/access`;
const KEY = "synthetic-key-value";
const PERMISSION = "capability.publishing.proofread@0.2.0";
const record = (): AppAccess => ({
  name: "Editor",
  access_id: "app",
  tenant_id: "demo",
  permissions: [PERMISSION],
  status: "active",
  secrets: [{ secret_id: "key1", created_at: "2026-01-01T00:00:00Z", status: "active", expires_at: null, last_used_at: null }],
});

function open(role: Role, initial?: AppAccess, workspaces = ["demo"]) {
  window.history.replaceState(null, "", "/#applications");
  const client = new QueryClient();
  const writes: unknown[] = [];
  const reads: string[] = [];
  let row = initial;
  vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
    if (init.method === "GET") {
      reads.push(path);
      if (path === "/v1/console/session") {
        return Response.json({ user: { id: "1", username: "ada", role }, csrf_token: "csrf" });
      }
      if (path === ROOT) return Response.json({ tenants: workspaces.map((tenant_id) => ({ tenant_id })) });
      if (path === BASE) return Response.json({ access: row ? [row] : [] });
      if (path === "/ready") return Response.json({ ready: true, dependencies: {} });
      throw new Error("Unexpected read");
    }
    const body = init.body && JSON.parse(String(init.body));
    writes.push([init.method, path, new Headers(init.headers).get("X-CSRF-Token"), body]);
    if (init.method === "POST") {
      row = row ?? { ...record(), ...body };
      return Response.json({ access: row, secret_id: "key1", secret: KEY }, { status: 201 });
    }
    if (init.method === "PATCH") {
      if (body.disabled !== undefined) row!.status = body.disabled ? "disabled" : "active";
      else Object.assign(row!, body);
    } else if (path.endsWith("/key1")) row!.secrets[0]!.status = "revoked";
    else row!.status = "revoked";
    return Response.json(row);
  });
  render(<StrictMode><QueryClientProvider client={client}><App /></QueryClientProvider></StrictMode>);
  return { client, writes, reads };
}

afterEach(() => window.history.replaceState(null, "", "/"));
const button = (name: string) => screen.getByRole("button", { name });
const press = (name: string) => fireEvent.click(button(name));
const enter = (name: string, value: string) => fireEvent.input(screen.getByRole("textbox", { name }), { target: { value } });

it.each(["operator", "viewer"] as const)("keeps access out of direct links and requests for %s", async (role) => {
  const { reads } = open(role);
  await screen.findByRole("link", { name: "Overview" });
  expect(screen.queryByRole("link", { name: "Applications" })).toBeNull();
  expect(reads.some((path) => path.startsWith(ROOT))).toBe(false);
});

it("waits for a workspace choice and never offers Evaluate as an application owner", async () => {
  const { reads, writes } = open("admin", record(), ["demo", "second", "__platform_playground__"]);
  const picker = await screen.findByRole("combobox", { name: "Workspace" });
  await waitFor(() => expect(picker).toHaveProperty("disabled", false));
  expect(reads).not.toContain(BASE);
  expect(screen.queryByRole("button", { name: "New application" })).toBeNull();
  fireEvent.click(picker);
  // jsdom keeps native popovers hidden even when their trigger is expanded.
  expect(picker.getAttribute("aria-expanded")).toBe("true");
  const choices = await screen.findAllByRole("option", { hidden: true });
  expect(choices.map((option) => option.textContent)).toEqual(["demo", "second"]);
  fireEvent.click(choices[0]!);
  await screen.findByText("Editor");
  expect(reads).toContain(BASE);
  expect(writes).toEqual([]);
});

it("does not overwrite permissions while renaming an application", async () => {
  const { writes } = open("admin", record());
  await screen.findByText("Editor");
  press("Edit access");
  enter("Application name", "Review desk");
  press("Save changes");
  await screen.findByText("Review desk");
  expect(writes).toEqual([["PATCH", BASE + "/app", "csrf", { name: "Review desk" }]]);
});

it("blocks another rotation while two keys are valid", async () => {
  const application = record();
  application.secrets.push({ ...application.secrets[0]!, secret_id: "key2", expires_at: "2030-01-01T00:00:00Z" });
  const { writes } = open("admin", application);
  await screen.findByText("Editor");
  expect(button("Rotate key")).toHaveProperty("disabled", true);
  expect(screen.getAllByRole("button", { name: "Revoke key" })).toHaveLength(2);
  expect(writes).toEqual([]);
});

it("creates only the selected grant, keeps the issued value out of caches and discards it on dismissal", async () => {
  const { client, writes } = open("admin");
  await screen.findByText(/No applications in this workspace/);
  press("New application");
  enter("Application name", " Editor ");
  expect(button("Create and show key")).toHaveProperty("disabled", true);
  press("Proofreading 0.2.0");
  enter("Permissions", PERMISSION + "\n" + PERMISSION);
  expect(button("Create and show key")).toHaveProperty("disabled", true);
  enter("Permissions", PERMISSION);
  press("Create and show key");
  await screen.findByText(KEY);
  expect(writes).toEqual([["POST", BASE, "csrf", { name: "Editor", permissions: [PERMISSION] }]]);
  expect(JSON.stringify(client.getQueriesData({}))).not.toContain(KEY);
  expect(client.getMutationCache().getAll()).toHaveLength(0);
  press("Dismiss key");
  expect(screen.queryByText(KEY)).toBeNull();
  expect(await screen.findByText("Editor")).toBeTruthy();
});

it("adds only missing workflow permissions and leaves existing grants intact until save", async () => {
  const { writes } = open("admin", { ...record(), permissions: ["text_embed", PERMISSION] });
  await screen.findByText("Editor");
  press("Edit access");
  press("Brief and proofread");
  const permissions = ["text_embed", PERMISSION, "capability.publishing.brief@0.1.0"];
  expect(screen.getByRole("textbox", { name: "Permissions" })).toHaveProperty("value", permissions.join("\n"));
  expect(button("Brief and proofread")).toHaveProperty("disabled", true);
  expect(writes).toEqual([]);
  press("Save changes");
  await waitFor(() => expect(writes).toEqual([["PATCH", BASE + "/app", "csrf", { permissions }]]));
});

it("adds the review agent and source brief without granting the optional second step",async()=>{
  const {writes}=open("admin",{...record(),permissions:["mcp.incoming"]});
  await screen.findByText("Editor");
  press("Edit access");
  press("Review agent");
  const permissions=["mcp.incoming","agent.publishing.review@0.1.0","capability.publishing.brief@0.1.0"];
  expect(screen.getByRole("textbox",{name:"Permissions"})).toHaveProperty("value",permissions.join("\n"));
  expect(button("Review agent")).toHaveProperty("disabled",true);
  expect(writes).toEqual([]);
  press("Save changes");
  await waitFor(()=>expect(writes).toEqual([["PATCH",BASE+"/app","csrf",{permissions}]]));
});

it("edits MCP directions independently and leaves workspace policy and existing tasks intact", async () => {
  const { writes } = open("admin", { ...record(), permissions: [PERMISSION, "mcp.incoming"] });
  await screen.findByText("Editor");
  press("Edit access");
  const incoming = screen.getByRole("checkbox", { name: /Incoming MCP/ });
  const outgoing = screen.getByRole("checkbox", { name: /Outgoing MCP/ });
  expect(incoming).toHaveProperty("checked", true);
  expect(outgoing).toHaveProperty("checked", false);
  fireEvent.click(outgoing);
  expect(incoming).toHaveProperty("checked", true);
  fireEvent.click(incoming);
  expect(outgoing).toHaveProperty("checked", true);
  expect(writes).toEqual([]);
  press("Save changes");
  await waitFor(() => expect(writes).toEqual([
    ["PATCH", BASE + "/app", "csrf", { permissions: [PERMISSION, "mcp.outgoing"] }],
  ]));
});

it("updates permissions, disables and enables access with explicit confirmation", async () => {
  const { writes } = open("admin", record());
  await screen.findByText("Editor");
  press("Edit access");
  expect(button("Save changes")).toHaveProperty("disabled", true);
  enter("Permissions", "text_embed");
  press("Save changes");
  await screen.findByText("text_embed");
  press("Disable");
  press("Cancel");
  expect(writes).toHaveLength(1);
  press("Disable");
  press("Disable application");
  await screen.findByRole("button", { name: "Enable" });
  press("Enable");
  press("Enable application");
  await screen.findByRole("button", { name: "Disable" });
  expect(writes).toEqual([
    ["PATCH", BASE + "/app", "csrf", { permissions: ["text_embed"] }],
    ["PATCH", BASE + "/app", "csrf", { disabled: true }],
    ["PATCH", BASE + "/app", "csrf", { disabled: false }],
  ]);
});

it("bounds overlap, rotates once and removes the value when leaving the page", async () => {
  const { writes } = open("admin", record());
  await screen.findByText("Editor");
  press("Rotate key");
  enter("Overlap in seconds", "604801");
  expect(button("Issue new key")).toHaveProperty("disabled", true);
  enter("Overlap in seconds", "0");
  press("Issue new key");
  await screen.findByText(KEY);
  expect(writes).toEqual([["POST", BASE + "/app/rotate", "csrf", { overlap_seconds: 0 }]]);
  fireEvent.click(screen.getByRole("link", { name: "Overview" }));
  await waitFor(() => expect(screen.queryByText(KEY)).toBeNull());
  fireEvent.click(screen.getByRole("link", { name: "Applications" }));
  await screen.findByText("Editor");
  expect(screen.queryByText(KEY)).toBeNull();
});

it("distinguishes one key from the whole record and prevents further edits on a revoked record", async () => {
  const { writes } = open("admin", record());
  await screen.findByText("Editor");
  press("Revoke key");
  expect(writes).toEqual([]);
  press("Permanently revoke key");
  await screen.findByText("key1 · revoked");
  press("Revoke access");
  expect(writes).toHaveLength(1);
  press("Permanently revoke access");
  await screen.findByText("revoked");
  expect(screen.queryByRole("button", { name: "Edit access" })).toBeNull();
  expect(writes).toEqual([
    ["DELETE", BASE + "/app/secrets/key1", "csrf", undefined],
    ["DELETE", BASE + "/app", "csrf", undefined],
  ]);
});

it("filters application access by public metadata only", async () => {
  const { writes } = open("admin", record());
  const search = await screen.findByRole("searchbox", { name: "Find application or permission" });
  for (const [value, visible] of [["key1", false], ["Proofread", true], ["missing", false], ["Editor", true]] as const) {
    fireEvent.change(search, { target: { value } });
    expect(Boolean(screen.queryByRole("region", { name: "Editor" }))).toBe(visible);
  }
  expect(writes).toEqual([]);
});
