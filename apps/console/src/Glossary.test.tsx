import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { expect, it, vi } from "vitest";

import type { GlossaryEntry, GlossaryFile, GlossaryVersion, Role } from "./api";
import { App } from "./App";

const BASE = "/v1/admin/tenants/demo/glossary";
const entry = (id: string, variant: string, preferred: string): GlossaryEntry => ({
  id,
  variants: [variant],
  preferred,
  reason: "Sentetik gerekçe.",
  exceptions: [],
});
const LINK = entry("T01", "link", "bağlantı");
const MAIL = entry("T02", "e-mail", "e-posta");
const REASON = LINK.reason;

type Call = { method: string; path: string; csrf?: string; body?: unknown };
const refuse = (status: number, code: string) =>
  Response.json({ detail: { error: { code, message: `raw ${code}` } } }, { status });

/** A synthetic gateway that keeps versions like the real one. The first `published` ones are published. */
function open(role: Role, versions: GlossaryEntry[][] = [], published = versions.length, active: string | null = null) {
  window.history.replaceState(null, "", "/#resources");
  const calls: Call[] = [];
  const state = { signedIn: true, id: "0190", active, refused: {} as Record<string, Response> };
  const stored: GlossaryVersion[] = versions.map((entries, index) => ({
    glossary: `yayin-tr@${index + 1}`,
    language: "tr",
    status: index < published ? "published" : "draft",
    created_at: "2026-01-01T10:00:00Z",
    published_at: index < published ? "2026-01-02T10:00:00Z" : null,
    conflicts: [],
    entries,
  }));
  const overview = () => ({
    tenant_id: "demo",
    active: state.active,
    required: true,
    versions: stored
      .map(({ entries, conflicts: _, ...version }) => ({
        ...version,
        entry_count: entries.length,
        published_by: version.published_at && "user:ada",
      }))
      .reverse(),
  });
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body, csrf: (init.headers as Record<string, string>)?.["X-CSRF-Token"] });
    const refused = state.refused[`${method} ${path}`];
    if (refused) return refused.clone();
    if (path === "/v1/console/session") {
      if (method === "DELETE") return new Response(null, { status: 204 });
      if (!state.signedIn) return refuse(401, "UNAUTHORIZED");
      const user = { id: state.id, username: "deniz", role };
      return Response.json({ user, csrf_token: "synthetic-csrf", idle_expires_at: "", expires_at: "" });
    }
    if (path === "/ready") {
      return Response.json({ ready: true, device_profile: "x", maintenance_mode: false, dependencies: {} });
    }
    if (path === "/v1/admin/tenants") return Response.json({ tenants: [{ tenant_id: "demo" }] });
    if (path === BASE) return Response.json(overview());
    if (path === `${BASE}/versions` && method === "POST") {
      const file = body as GlossaryFile;
      stored.push({
        glossary: `${file.glossary_id}@${stored.length + 1}`,
        language: file.language,
        status: "draft",
        created_at: "2026-01-03T10:00:00Z",
        published_at: null,
        conflicts: [],
        entries: file.entries,
      });
      return Response.json(stored.at(-1), { status: 201 });
    }
    if (path === `${BASE}/active` && method === "PUT") {
      state.active = body.glossary;
      return Response.json(overview());
    }
    const [, reference, action] = /versions\/([^/]+)(?:\/(\w+))?$/.exec(path) ?? [];
    const version = stored.find((item) => item.glossary === reference);
    if (!version) throw new TypeError(`Unexpected ${method} ${path}`);
    if (action === "publish") Object.assign(version, { status: "published", published_at: "2026-01-04T10:00:00Z" });
    if (action === "check") {
      const start = Array.from(body.text as string).findIndex((_, at, all) => all.slice(at, at + 4).join("") === "link");
      const term = {
        kind: "terminology",
        severity: "minor",
        action: "suggest",
        spans: [{ field: "body", start, end: start + 4, text: "link" }],
        replacement: "bağlantı",
        preferred: "bağlantı",
        reason: REASON,
        source: `${reference}/T01`,
        review_reason: null,
      };
      return Response.json({ glossary: reference, status: "complete", findings: start < 0 ? [] : [term] });
    }
    return Response.json(version);
  });
  const client = new QueryClient();
  render(
    <StrictMode>
      <QueryClientProvider client={client}>
        <App />
      </QueryClientProvider>
    </StrictMode>,
  );
  return { calls, client, state };
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const press = (name: string | RegExp) => fireEvent.click(button(name));
const type = (label: string | RegExp, value: string) =>
  fireEvent.input(screen.getByLabelText(label), { target: { value } });
const writes = (calls: Call[]) => calls.filter((call) => call.method !== "GET");
const items = (name: string) => within(screen.getByRole("list", { name })).queryAllByRole("listitem");
const pick = (name: string, content: string) =>
  fireEvent.change(screen.getByLabelText("Glossary file"), { target: { files: [new File([content], name)] } });

async function openVersion(reference: string) {
  fireEvent.click(await screen.findByRole("button", { name: `Open ${reference}` }));
  await screen.findByRole("list", { name: "Entries" });
}

it("shows a viewer the versions, the active one and who published it, without any action", async () => {
  const { calls } = open("viewer", [[LINK], [LINK, MAIL], [MAIL]], 2, "yayin-tr@2");
  await screen.findByRole("list", { name: "Versions" });
  const rows = items("Versions").map((row) => row.textContent!);
  expect(rows.map((text) => /yayin-tr@\d(Active)?(Draft|Published)/.exec(text)?.[0])).toEqual([
    "yayin-tr@3Draft",
    "yayin-tr@2ActivePublished",
    "yayin-tr@1Published",
  ]);
  expect(rows[1]).toMatch(/2 entries\. Published Jan 2, 2026.* by ada/);
  expect(screen.queryByRole("button", { name: /Open|New|Import|Publish|Activate/ })).toBeNull();
  expect(calls.some((call) => call.path.includes("/versions"))).toBe(false);
});

it("saves a new version from an existing one and offers an operator no publication", async () => {
  const { calls } = open("operator", [[LINK, MAIL]], 1);
  await openVersion("yayin-tr@1");
  expect(screen.queryByRole("button", { name: /Publish|Activate/ })).toBeNull();
  press("Edit in a new draft");
  expect(button("Save draft")).toHaveProperty("disabled", true);

  press("Edit T01");
  expect(document.activeElement).toBe(screen.getByLabelText("Unwanted forms"));
  type("Unwanted forms", "link\n hyperlink \n\n");
  type(/^Exceptions/, "Link Teknoloji");
  press("Close T01");
  expect(document.activeElement).toBe(button("Edit T01"));
  press("Remove T02");
  expect(document.activeElement).toBe(button("Undo"));
  press("Undo");
  expect(items("Entries").map((row) => row.textContent!.slice(0, 3))).toEqual(["T01", "T02"]);
  press("Remove T02");
  press("Add entry");
  type("Unwanted forms", "online");
  type("Preferred form", "çevrim içi");
  type("Reason", REASON);
  press("Save draft");

  expect(await screen.findByText(/^Saved as yayin-tr@2/)).toBeTruthy();
  const entries = [
    entry("T03", "online", "çevrim içi"),
    { ...LINK, variants: ["link", "hyperlink"], exceptions: ["Link Teknoloji"] },
  ];
  const body = { glossary_id: "yayin-tr", language: "tr", entries };
  expect(writes(calls)).toEqual([{ method: "POST", path: `${BASE}/versions`, csrf: "synthetic-csrf", body }]);
});

it("shows errors and conflicts at their entries and sends nothing while there is an error", async () => {
  const { calls } = open("operator");
  fireEvent.click(await screen.findByRole("button", { name: "New glossary" }));
  type("Glossary ID", "yayin-tr");
  press("Add entry");
  const problems = () => screen.queryByRole("group", { name: "Entries with problems" })?.textContent ?? "";
  expect(problems()).toBe("");
  press("Save draft");
  expect(problems()).toContain("1 entry: must be corrected");
  expect(screen.getByText("Enter at least one unwanted form.")).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByLabelText("Unwanted forms"));
  type("Unwanted forms", "link");
  type("Preferred form", "bağlantı");
  type("Reason", REASON);
  expect(problems()).toBe("");
  press("Close T01");

  press("Add entry");
  type("Unwanted forms", "LİNK");
  type("Preferred form", "köprü");
  type("Reason", REASON);
  expect(problems()).toContain("2 entries: conflict with another entry");
  const [second, first] = items("Entries");
  expect(first!.textContent).toContain("“link” is also an unwanted form in T02.");
  expect(second!.textContent).toContain("“LİNK” is also an unwanted form in T01.");
  expect(writes(calls)).toEqual([]);
  press("Save draft");
  await screen.findByText(/^Saved as yayin-tr@1/);
});

it("keeps the draft when the gateway refuses it", async () => {
  const { state } = open("operator", [[LINK]]);
  await openVersion("yayin-tr@1");
  press("Edit in a new draft");
  press("Remove T01");
  press("Undo");
  press("Edit T01");
  type("Reason", "Yeni gerekçe.");
  state.refused[`POST ${BASE}/versions`] = refuse(422, "INVALID_REQUEST");
  press("Save draft");
  expect((await screen.findByRole("alert")).textContent).toContain("Nothing was saved");
  expect(screen.getByLabelText("Reason")).toHaveProperty("value", "Yeni gerekçe.");
});

it("lets an admin change the glossary requirement without changing versions", async () => {
  const { calls } = open("admin", [[LINK]], 1, "yayin-tr@1");
  await openVersion("yayin-tr@1");
  press("Glossary requirement…");
  const required = await screen.findByRole("checkbox", { name: /Require a matching glossary/ });
  expect(required).toHaveProperty("checked", true);
  fireEvent.click(required);
  expect(writes(calls)).toHaveLength(0);
  press("Save requirement");
  await waitFor(() => expect(writes(calls).map((call) => call.body)).toEqual([{ glossary: "yayin-tr@1", required: false }]));
});

it("compares with the active version, publishes, activates and goes back in separate steps", async () => {
  const next = [{ ...LINK, preferred: "bağ" }, entry("T03", "online", "çevrim içi")];
  const { calls } = open("admin", [[LINK, MAIL], next], 1, "yayin-tr@1");
  await openVersion("yayin-tr@2");
  press("Publish…");
  expect(await screen.findByText(/1 new, 1 changed, 1 removed/)).toBeTruthy();
  expect(items("Changes").map((row) => row.textContent)).toEqual([
    "Changed T01Preferred form: before “bağlantı”, now “bağ”",
    "New T03: online → çevrim içi",
    "Removed T02: e-mail → e-posta",
  ]);
  expect(writes(calls)).toEqual([]);
  press("Publish yayin-tr@2");
  expect(await screen.findByText(/is published\. It is not active yet/)).toBeTruthy();
  expect(writes(calls).map((call) => call.path)).toEqual([`${BASE}/versions/yayin-tr@2/publish`]);

  press(/^Activate…/);
  await screen.findByRole("list", { name: "Changes" });
  press("Activate yayin-tr@2");
  await screen.findByText("yayin-tr@2 is active for workspace demo.");
  await openVersion("yayin-tr@1");
  press(/^Activate…/);
  await screen.findByRole("list", { name: "Changes" });
  press("Activate yayin-tr@1");
  await screen.findByText("yayin-tr@1 is active for workspace demo.");
  // The requirement of the workspace is not changed on the way.
  expect(writes(calls).slice(1).map((call) => call.body)).toEqual([
    { glossary: "yayin-tr@2", required: true },
    { glossary: "yayin-tr@1", required: true },
  ]);
});

it("tries a draft on a text and drops the result when the text changes", async () => {
  const { calls } = open("operator", [[LINK]], 0);
  await openVersion("yayin-tr@1");
  // The emoji is one code point and two UTF-16 units.
  type("Text to check", "🙂 Yeni link var.");
  press("Check the text");
  expect(await screen.findByText("1 term found with yayin-tr@1.")).toBeTruthy();
  expect(document.querySelector("mark")?.textContent).toBe("link1");
  expect(items("Found terms")[0]!.textContent).toContain("Suggested: bağlantı");
  expect(writes(calls).map((call) => call.path)).toEqual([`${BASE}/versions/yayin-tr@1/check`]);
  type("Text to check", "Temiz.");
  expect(document.querySelector("mark")).toBeNull();
  press("Check the text");
  expect(await screen.findByText(/finds none of its terms/)).toBeTruthy();
});

it("imports the documented file and shows its problems, and refuses another format", async () => {
  open("operator", [[LINK]]);
  await screen.findByRole("list", { name: "Versions" });
  pick("terms.csv", "variant,preferred");
  expect((await screen.findByRole("alert")).textContent).toBe("terms.csv was not imported. The file is not valid JSON.");
  const file = { glossary_id: "yayin-tr", language: "tr", entries: [LINK, { ...MAIL, preferred: "" }] };
  pick("terms.json", JSON.stringify(file));
  expect(await screen.findByText("Draft from terms.json")).toBeTruthy();
  expect(items("Entries")[1]!.textContent).toContain("Enter the preferred form.");
  expect(button("Save draft")).toHaveProperty("disabled", false);
});

it("exports a version in the format that can be imported", async () => {
  open("operator", [[LINK]]);
  const files: Blob[] = [];
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: (blob: Blob) => `blob:${files.push(blob)}`, revokeObjectURL: () => {} }));
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.download).toBe("yayin-tr@1.json");
  });
  await openVersion("yayin-tr@1");
  press("Export JSON file");
  expect(click).toHaveBeenCalledOnce();
  click.mockRestore();
  const text = await new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.readAsText(files[0]!);
  });
  expect(JSON.parse(String(text))).toEqual({ glossary_id: "yayin-tr", language: "tr", entries: [LINK] });
});

it("never drops unsaved changes without asking", async () => {
  const { calls, client, state } = open("operator", [[LINK]]);
  const leaving = () => !window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
  await openVersion("yayin-tr@1");
  press("Edit in a new draft");
  expect(leaving()).toBe(false);
  press("Edit T01");
  type("Reason", "Yeni gerekçe.");
  expect(leaving()).toBe(true);

  // Another page of the console.
  act(() => void (window.location.hash = "#overview"));
  await screen.findByText("Gateway is ready");
  act(() => void (window.location.hash = "#resources"));
  await waitFor(() => expect(screen.getByLabelText("Reason")).toHaveProperty("value", "Yeni gerekçe."));

  press("Discard");
  press("Cancel");
  press("Sign out");
  expect(screen.getByText("Sign out without saving the glossary draft?")).toBeTruthy();
  press("Cancel");
  expect(writes(calls)).toEqual([]);

  // The session ends, and the same person signs in again.
  state.signedIn = false;
  await client.refetchQueries({ queryKey: ["session"] });
  await screen.findByRole("button", { name: "Sign in" });
  expect(leaving()).toBe(true);
  state.signedIn = true;
  await act(() => client.refetchQueries({ queryKey: ["session"] }));
  expect(await screen.findByText(/unsaved changes from before/)).toBeTruthy();
  press("Edit T01");
  expect(screen.getByLabelText("Reason")).toHaveProperty("value", "Yeni gerekçe.");

  press("Sign out");
  press("Sign out and lose the changes");
  await screen.findByRole("button", { name: "Sign in" });
  expect(leaving()).toBe(false);
});

it("drops the draft of an expired session when another person signs in", async () => {
  const { client, state } = open("operator", [[LINK]]);
  const leaving = () => !window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
  const session = () => act(() => client.refetchQueries({ queryKey: ["session"] }));
  const expire = async () => {
    state.signedIn = false;
    await session();
    await screen.findByRole("button", { name: "Sign in" });
    state.signedIn = true;
  };
  await openVersion("yayin-tr@1");
  press("Edit in a new draft");
  press("Edit T01");
  type("Reason", "Yeni gerekçe.");
  await expire();
  expect(leaving()).toBe(true);

  // The other person starts on a page that does not touch the glossary.
  act(() => void (window.location.hash = "#overview"));
  state.id = "0191";
  await session();
  await screen.findByText("Gateway is ready");
  expect(leaving()).toBe(false);

  // The draft is gone for good, also for the person who wrote it.
  await expire();
  act(() => void (window.location.hash = "#resources"));
  state.id = "0190";
  await session();
  await screen.findByRole("list", { name: "Versions" });
  expect(screen.queryByText(/unsaved changes from before/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Save draft" })).toBeNull();
});

it("searches a few hundred entries without hiding the one being edited", async () => {
  const many = Array.from({ length: 300 }, (_, index) => entry(`T${index + 1}`, `terim${index + 1}`, `karşılık${index + 1}`));
  open("operator", [many]);
  await openVersion("yayin-tr@1");
  press("Edit in a new draft");
  press("Edit T7");
  fireEvent.input(screen.getByRole("searchbox"), { target: { value: "TERİM299" } });
  expect(screen.getByText("2 of 300 entries shown.")).toBeTruthy();
  expect(button("Close T7")).toBeTruthy();
  expect(button("Edit T299")).toBeTruthy();
});
