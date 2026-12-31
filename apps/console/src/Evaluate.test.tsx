import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import type { Finding, Role } from "./api";
import { App } from "./App";

const BASE = "/v1/admin/playground/capabilities/publishing.proofread";
const FIRST = "model-one";
const SECOND = "model-two";
const BLOCKED = "model-blocked";

const target = (model: string, reason = "ALLOWED") => ({
  model,
  default: model === FIRST,
  allowed: reason === "ALLOWED",
  reason,
});
const conflict: Finding = {
  kind: "meaning_conflict",
  severity: "major",
  action: "review",
  spans: [
    { field: "body", start: 41, end: 49, text: "40 stant" },
    { field: "body", start: 69, end: 77, text: "45 stant" },
  ],
  replacement: null,
  reason: "Stant sayısı iki yerde farklı.",
};
const wrong: Finding = {
  ...conflict,
  spans: [
    { field: "body", start: 2, end: 7, text: "Çocuk" },
    { field: "body", start: 41, end: 49, text: "40 stant" },
  ],
  reason: "Yanlış uyarı.",
};

type Reply = Finding[] | { output: object } | { status: number; code: string } | { answeredBy: string };
type Call = { method: string; path: string; csrf?: string; body?: { model: string; run: { version: string; input: object } } };

const refuse = (status: number, code: string) =>
  Response.json({ detail: { error: { code, message: `raw ${code}` } } }, { status });

/** Synthetic gateway. `replies` maps a model to its answer. */
function open(targets: object[], replies: Record<string, Reply> = {}, role: Role = "operator") {
  window.history.replaceState(null, "", "/#evaluate");
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body, csrf: (init.headers as Record<string, string>)?.["X-CSRF-Token"] });
    if (path === "/v1/console/session") {
      const user = { id: "0190", username: "deniz", role };
      return Response.json({ user, csrf_token: "synthetic-csrf", idle_expires_at: "", expires_at: "" });
    }
    if (path === "/v1/admin/health/detail") return Response.json({});
    if (path === "/ready") {
      return Response.json({ ready: true, device_profile: "x", maintenance_mode: false, dependencies: {} });
    }
    if (path.startsWith(`${BASE}/versions/`)) {
      return Response.json({
        capability_id: "publishing.proofread",
        version: path.split("/").at(-1),
        execution: "local",
        external_allowed: false,
        limitations: ["Sentetik sınır"],
        targets,
      });
    }
    const reply = replies[body?.model];
    if (method !== "POST" || path !== `${BASE}/run` || !reply) throw new TypeError(`Unexpected ${method} ${path}`);
    if ("status" in reply) return refuse(reply.status, reply.code);
    return Response.json({
      model: "answeredBy" in reply ? reply.answeredBy : body.model,
      duration_ms: 1234,
      result: {
        capability_id: "publishing.proofread",
        version: body.run.version,
        output: "output" in reply ? reply.output : { findings: Array.isArray(reply) ? reply : [conflict] },
      },
    });
  });
  render(
    <StrictMode>
      <QueryClientProvider client={new QueryClient()}>
        <App />
      </QueryClientProvider>
    </StrictMode>,
  );
  return calls;
}

const runs = (calls: Call[]) => calls.filter((call) => call.method === "POST");
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const result = (letter: string) => screen.findByRole("region", { name: new RegExp(`^Result ${letter}:`) });
const cells = (letter: string) => {
  const column = screen.getAllByRole("columnheader").findIndex((header) => header.textContent?.startsWith(`${letter}: `));
  expect(column).toBeGreaterThan(0);
  return screen
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("cell")[column - 1]!.textContent);
};

async function preview(...more: string[]) {
  await screen.findByRole("checkbox", { name: FIRST });
  for (const model of more) fireEvent.click(screen.getByRole("checkbox", { name: model }));
  press(/^PRF-03/);
  press("Preview");
  await screen.findByText(/No model has been called yet/);
}

const finished = () => screen.findByText("The run is finished.");

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

it("previews without a model call, then sends one text to each model", async () => {
  const calls = open([target(FIRST), target(SECOND)], { [FIRST]: [conflict], [SECOND]: [wrong, conflict] });
  await preview(SECOND);
  expect(runs(calls)).toEqual([]);
  expect(screen.getByText(/Nothing leaves this site/)).toBeTruthy();

  press("Run both models");
  await finished();
  const sent = runs(calls);
  expect(sent.map((call) => call.body?.model)).toEqual([FIRST, SECOND]);
  expect(sent[0]!.body!.run.version).toBe("0.1.0");
  expect(sent[0]!.body!.run).toEqual(sent[1]!.body!.run);
  expect(sent.every((call) => call.csrf === "synthetic-csrf")).toBe(true);

  const a = await result("A");
  const marks = [...a.querySelectorAll("mark")].map((mark) => mark.textContent);
  expect(marks).toEqual(["40 stantA1", "45 stantA1"]);
  expect(within(a).getByText("Stant sayısı iki yerde farklı.")).toBeTruthy();
  expect(screen.getByText("1 (A1 and B2)")).toBeTruthy();
  expect(screen.getByText("1 (B1)")).toBeTruthy();
  expect(cells("B")).toEqual(["2", "0", "0", "2", "1.2 s"]);
});

it("keeps the same model with thinking apart by name and setting", async () => {
  const thinking = { model: FIRST, max_tokens: 8192, max_seconds: 300 };
  const calls = open([target(FIRST), { ...target("second-name"), thinking }], {
    [FIRST]: [conflict],
    "second-name": { status: 502, code: "OUTPUT_LIMIT_REACHED" },
  });
  await preview("second-name (thinking on)");
  expect(screen.getByText(/Runs model-one with thinking, up to 8192 output tokens and 300 seconds/)).toBeTruthy();
  press("Run both models");
  await finished();
  expect(runs(calls).map((call) => call.body?.model)).toEqual([FIRST, "second-name"]);
  expect((await result("A")).textContent).not.toContain("thinking on");
  const b = await result("B");
  expect(b.textContent).toContain("B: second-name (thinking on)");
  expect(b.textContent).toContain("The output limit was used up by thinking");
});

it("runs the version with terminology and names what was checked", async () => {
  const term: Finding = {
    kind: "terminology",
    severity: "minor",
    action: "review",
    spans: [{ field: "body", start: 2, end: 7, text: "Çocuk" }],
    replacement: null,
    reason: "Sentetik gerekçe.",
    source: "yayin-tr@4/T01",
    review_reason: "possible_name",
  };
  const output = (status: string, glossary: string | null, findings: Finding[]) => ({
    output: { findings, glossary, checks: { terminology: { status } } },
  });
  const calls = open([target(FIRST), target(SECOND)], {
    [FIRST]: output("complete", "yayin-tr@4", [term]),
    [SECOND]: output("not_configured", null, []),
  });
  fireEvent.click(await screen.findByRole("radio", { name: "0.2.0 with terminology" }));
  await preview(SECOND);
  expect(screen.getByText(/^Preview of/).textContent).toContain("0.2.0");
  press("Run both models");
  await finished();
  expect(runs(calls).map((call) => call.body?.run.version)).toEqual(["0.2.0", "0.2.0"]);
  const a = await result("A");
  expect(a.textContent).toContain("Terms were checked with glossary yayin-tr@4.");
  expect(a.textContent).toContain("yayin-tr@4/T01");
  expect(a.textContent).toContain("an editor has to decide: possible name");
  expect((await result("B")).textContent).toContain("Terms were not checked");
});

it("counts marks per model and keeps them in the page only", async () => {
  const calls = open([target(FIRST), target(SECOND)], { [FIRST]: [conflict], [SECOND]: [wrong, conflict] });
  await preview(SECOND);
  press("Run both models");
  await finished();
  const mark = (id: string, name: string) =>
    fireEvent.click(within(screen.getByRole("group", { name: `Mark finding ${id}` })).getByRole("button", { name }));
  mark("B1", "False");
  mark("B2", "Correct");
  mark("A1", "Correct");
  expect(cells("A")).toEqual(["1", "1", "0", "0", "1.2 s"]);
  expect(cells("B")).toEqual(["2", "1", "1", "0", "1.2 s"]);
  mark("A1", "Correct");
  expect(cells("A")).toEqual(["1", "0", "0", "1", "1.2 s"]);
  expect(screen.getByText(/Your marks are not saved/)).toBeTruthy();
  expect(runs(calls)).toHaveLength(2);
  expect(window.localStorage.length + window.sessionStorage.length).toBe(0);
  expect(window.location.href).not.toContain("stant");

  // A look at the overview keeps them. A new run of the same text does not.
  window.location.hash = "#overview";
  await screen.findByText("Gateway is ready");
  window.location.hash = "#evaluate";
  await waitFor(() => expect(cells("B")).toEqual(["2", "1", "1", "0", "1.2 s"]));
  press("Preview");
  fireEvent.click(await screen.findByRole("button", { name: "Run both models" }));
  await waitFor(() => expect(runs(calls)).toHaveLength(4));
  await finished();
  expect(cells("B")).toEqual(["2", "0", "0", "2", "1.2 s"]);
});

it("sends nothing to a model that is not allowed", async () => {
  const calls = open([target(FIRST), target(BLOCKED, "TASK_NOT_APPROVED")], { [FIRST]: [] });
  await preview(BLOCKED);
  expect(screen.getByText(/not allowed, receives nothing/)).toBeTruthy();
  press("Run one model");
  await finished();
  expect(runs(calls).map((call) => call.body?.model)).toEqual([FIRST]);
  expect((await result("B")).textContent).toContain("Nothing was sent to this model");
  expect(cells("A")).toEqual(["0", "0", "0", "0", "1.2 s"]);
  expect(cells("B")).toEqual(Array(5).fill("Not measured"));
});

it.each([
  [{ status: 504, code: "TIMEOUT" }, "did not answer in time"],
  [{ status: 502, code: "SCHEMA_VALIDATION_FAILED" }, "was refused"],
  [{ status: 502, code: "MODEL_MISMATCH" }, "the answer was dropped"],
  // The page repeats the check, so a wrong model never gets credit here either.
  [{ answeredBy: SECOND }, "the answer was dropped"],
])("keeps the other result when one model fails with %o", async (reply, text) => {
  open([target(FIRST), target(SECOND)], { [FIRST]: reply, [SECOND]: [conflict] });
  await preview(SECOND);
  press("Run both models");
  await finished();
  const a = await result("A");
  expect(a.textContent).toContain(text);
  expect(a.querySelector("mark")).toBeNull();
  expect(cells("A")).toEqual(Array(5).fill("Not measured"));
  expect(cells("B")).toEqual(["1", "0", "0", "1", "1.2 s"]);
  expect(screen.getByText(/There is no comparison/)).toBeTruthy();
});

it("stays useful with one model and says why there is no second", async () => {
  open([target(FIRST)], { [FIRST]: [conflict] });
  expect(await screen.findByText(/approved only one local model/)).toBeTruthy();
  await preview();
  press("Run one model");
  await finished();
  expect((await result("A")).querySelectorAll("mark")).toHaveLength(2);
  expect(screen.queryByText("Comparison")).toBeNull();
});

it("drops an outdated preview and refuses an empty or oversized text", async () => {
  open([target(FIRST)]);
  await preview();
  const body = screen.getByLabelText("Body");
  fireEvent.change(body, { target: { value: "Yeni metin" } });
  expect(screen.queryByText(/No model has been called yet/)).toBeNull();
  const enabled = () => !(screen.getByRole("button", { name: "Preview" }) as HTMLButtonElement).disabled;
  expect(enabled()).toBe(true);
  fireEvent.change(body, { target: { value: " \n" } });
  expect(enabled()).toBe(false);
  // Each emoji is one character here and two in JavaScript.
  fireEvent.change(body, { target: { value: "🎪".repeat(16384) } });
  expect(enabled()).toBe(true);
  fireEvent.change(body, { target: { value: "🎪".repeat(16385) } });
  expect(enabled()).toBe(false);
});

it("sends viewers to the dashboard and only asks for viewer health data", async () => {
  const calls = open([target(FIRST)], {}, "viewer");
  expect(await screen.findByText("Gateway is ready")).toBeTruthy();
  expect(screen.queryByRole("link", { name: "Evaluate" })).toBeNull();
  expect(calls.filter(({path}) => path.startsWith("/v1/admin/")).every(
    ({method,path}) => method === "GET" && path === "/v1/admin/health/detail",
  )).toBe(true);
});
it("shows no preview when the targets cannot be reloaded", async () => {
  open([target(FIRST)]);
  await screen.findByRole("checkbox", { name: FIRST });
  press(/^PRF-03/);
  vi.stubGlobal("fetch", async () => refuse(503, "BACKEND_UNAVAILABLE"));
  press("Preview");
  await screen.findByText(/The models could not be loaded/);
  expect(screen.queryByText(/No model has been called yet/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Run one model" })).toBeNull();
});

it("loads the models again after the first request failed", async () => {
  open([target(FIRST)]);
  const working = fetch;
  let broken = true;
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) =>
    broken && path.startsWith(BASE) ? refuse(503, "BACKEND_UNAVAILABLE") : working(path, init),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
  broken = false;
  fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
  expect((await screen.findByRole("checkbox", { name: FIRST })).getAttribute("aria-checked")).toBe("true");
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
});
