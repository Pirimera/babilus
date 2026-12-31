import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, expect, it, vi } from "vitest";

import type { Case, EvaluationRun, Finding, Report, Role, Trial } from "./api";
import { App } from "./App";
import { measures, median } from "./measures";

const BASE = "/v1/admin/evaluations";
const ID = "00000000-0000-4000-8000-000000000001";
const NEXT = "00000000-0000-4000-8000-000000000002";
const BODY = "Fuarda 40 stant var. Kapanışta 45 stant sayıldı.";

const cases: Case[] = [
  { id: "TR-01", group: "short", words: 8, verdict: "clean", expected_errors: 0 },
  { id: "TR-02", group: "short", words: 9, verdict: "clean", expected_errors: 0 },
  { id: "TR-03", group: "long", words: 300, verdict: "contradiction", expected_errors: 2 },
  { id: "TR-04", group: "short", words: 7, verdict: "ambiguous", expected_errors: 0 },
];

const trial = (position: number, slot: "A" | "B", name: string, more: Partial<Trial> = {}): Trial => ({
  position,
  case_id: name,
  slot,
  repeat: 1,
  state: "answered",
  code: null,
  confirmed_model: `${slot}:tag`,
  duration_ms: position * 1000,
  marks: [],
  conflicts: [],
  reviews: [],
  ...more,
});

const run: EvaluationRun = {
  id: ID,
  set: { id: "set", version: "1.0.0", title: "Synthetic set", sha256: "x" },
  capability_id: "publishing.proofread",
  capability_version: "0.1.0",
  targets: [
    { slot: "A", model: "model-one", engine_model: "A:tag", thinking: null, confirmed_models: ["A:tag"] },
    { slot: "B", model: "model-two", engine_model: "B:tag", thinking: null, confirmed_models: ["B:tag"] },
  ],
  repeats: 1,
  planned: 8,
  finished: 8,
  state: "completed",
  waiting: null,
  stop_reason: null,
  created_by: "user:deniz",
  created_at: "2026-12-24T10:00:00Z",
  finished_at: "2026-12-24T10:05:00Z",
  cancelled_by: null,
};

const report = (): Report => ({
  run,
  cases,
  trials: [
    trial(1, "A", "TR-01"),
    trial(2, "A", "TR-02", { marks: ["false"] }),
    trial(3, "A", "TR-03", { marks: ["correct"], conflicts: ["correct", "missed"] }),
    trial(4, "A", "TR-04", { marks: ["unscored"] }),
    trial(5, "B", "TR-01"),
    trial(6, "B", "TR-02"),
    // A refused answer must not count as two missed errors.
    trial(7, "B", "TR-03", { state: "refused", code: "QUOTE_NOT_FOUND", confirmed_model: null }),
    trial(8, "B", "TR-04", { state: "failed", code: "TIMEOUT", confirmed_model: null }),
  ],
});

const finding: Finding = {
  kind: "meaning_conflict",
  severity: "major",
  action: "review",
  spans: [
    { field: "body", start: 7, end: 15, text: "40 stant" },
    { field: "body", start: 31, end: 39, text: "45 stant" },
  ],
  replacement: null,
  reason: "Stant sayısı iki yerde farklı.",
};

type Call = { method: string; path: string; csrf?: string; body?: unknown };

/** Synthetic gateway that keeps one report and its marks. */
function open(hash: string, { role = "operator", data = report(), published = true }: {
  role?: Role; data?: Report; published?: boolean;
} = {}) {
  window.history.replaceState(null, "", `/${hash}`);
  const calls: Call[] = [];
  const state = { report: data as Report | undefined };
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body, csrf: (init.headers as Record<string, string>)?.["X-CSRF-Token"] });
    if (path === "/v1/console/session") {
      const user = { id: "0190", username: "deniz", role };
      return Response.json({ user, csrf_token: "synthetic-csrf", idle_expires_at: "", expires_at: "" });
    }
    if (path.startsWith("/v1/admin/playground/")) {
      const target = (model: string, reason = "ALLOWED") => ({
        model,
        default: model === "model-one",
        allowed: reason === "ALLOWED",
        reason,
      });
      return Response.json({
        capability_id: "publishing.proofread",
        version: path.endsWith("/0.2.0") ? "0.2.0" : "0.1.0",
        limitations: [],
        targets: [target("model-one"), target("model-two"), target("model-three", "NOT_APPROVED")],
      });
    }
    const route = `${method} ${path.replace(BASE, "")}`;
    const current = state.report;
    if (path === "/v1/admin/tenants/__platform_playground__/glossary") {
      return Response.json({
        active: "terms@2",
        versions: [
          { glossary: "terms@1", language: "tr", status: "draft" },
          { glossary: "terms@2", language: "tr", status: published ? "published" : "draft" },
          { glossary: "english@1", language: "en", status: "published" },
        ],
      });
    }
    if (route === "GET /sets") {
      const set = { id: "set", version: "1.0.0", title: "Synthetic set", capability_id: "publishing.proofread" };
      const counts = { cases: 52, clean: 31, contradictory: 18, ambiguous: 3, expected_errors: 19 };
      return Response.json({ sets: [{ ...set, ...counts, locale: "tr", capability_versions: ["0.1.0", "0.2.0"] }] });
    }
    if (route === "GET /runs") return Response.json({ runs: current ? [current.run] : [] });
    if (route === "POST /runs") {
      const next = { ...run, capability_version: body.capability_version, glossary: body.glossary, id: NEXT, state: "running" as const, finished: 0 };
      state.report = { run: next, cases, trials: [] };
      return Response.json(next, { status: 202 });
    }
    if (current && path.startsWith(`${BASE}/runs/${current.run.id}`)) {
      const rest = route.replace(`/runs/${current.run.id}`, "");
      if (rest === "GET ") return Response.json(current);
      if (rest === "POST /cancel") {
        current.run = { ...current.run, state: "cancelled", waiting: null, cancelled_by: "user:deniz" };
        return Response.json(current.run);
      }
      if (rest === "DELETE ") {
        state.report = undefined;
        return new Response(null, { status: 204 });
      }
      if (rest === "GET /cases/TR-03") {
        const sides = finding.spans.map((span) => [span]);
        const trials = current.trials
          .filter((item) => item.case_id === "TR-03")
          .map((item) => ({ ...item, findings: item.state === "answered" ? [finding] : [] }));
        return Response.json({
          case: cases[2],
          input: { title: null, body: BODY },
          expected: [sides, sides],
          note: "",
          trials,
        });
      }
      const mark = rest.match(/^PUT \/trials\/(\d+)\/findings\/(\d+)\/mark$/);
      if (mark) {
        const item = current.trials.find((other) => other.position === Number(mark[1]))!;
        const review = { finding: 1, verdict: body.verdict, marked_by: "user:ada", marked_at: "2026-12-24T11:00:00Z" };
        item.reviews = body.verdict ? [review] : [];
        return new Response(null, { status: 204 });
      }
    }
    if (current === undefined || path.startsWith(`${BASE}/runs/`)) {
      return Response.json({ detail: { error: { code: "EVALUATION_NOT_FOUND", message: "x" } } }, { status: 404 });
    }
    throw new TypeError(`Unexpected ${method} ${path}`);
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

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const writes = (calls: Call[]) => calls.filter((call) => call.method !== "GET");

afterEach(() => window.history.replaceState(null, "", "/"));

it("counts each number from the calls it lists", () => {
  const rows = (slot: "A" | "B") =>
    Object.fromEntries(
      measures(report(), slot).map(({ key, value, total, trials }) => [
        key,
        [value, total, trials.map((item) => item.case_id).join(" ")],
      ]),
    );
  const a = rows("A");
  expect(a.clean).toEqual([1, 2, "TR-02"]);
  expect(a.found).toEqual([1, 2, "TR-03"]);
  expect(a.missed).toEqual([1, 2, "TR-03"]);
  expect(a.false).toEqual([1, 2, "TR-02"]);
  expect(a.unscored).toEqual([1, undefined, "TR-04"]);
  expect(a.duration).toEqual([2500, undefined, "TR-04 TR-03 TR-02 TR-01"]);
  const b = rows("B");
  expect(b.trials).toEqual([4, 4, "TR-01 TR-02 TR-03 TR-04"]);
  expect(b.answered).toEqual([2, 4, "TR-01 TR-02"]);
  expect(b.refused).toEqual([1, 4, "TR-03"]);
  expect(b.failed).toEqual([1, 4, "TR-04"]);
  // Nothing was measured, which differs from no missed error.
  expect(b.missed).toEqual([null, 0, ""]);
  expect(median([3, 1, 2])).toBe(2);
  expect(median([])).toBeNull();
});

it("excludes missing timings from the median and keeps the measured calls", () => {
  const data = report();
  data.trials[0]!.duration_ms = null;
  data.trials[1]!.duration_ms = 0;
  const duration = () => measures(data, "A").find((row) => row.key === "duration")!;
  expect(duration().value).toBe(3000);
  expect(duration().trials.map((item) => item.position)).toEqual([4, 3, 2]);
  for (const item of data.trials) item.duration_ms = null;
  expect(duration()).toMatchObject({ value: null, trials: [] });
});

it("filters both models, the text list and review positions by length and repeat without rerunning", async () => {
  const data = report();
  data.run = { ...run, repeats: 2, planned: 16, finished: 16 };
  const again = data.trials.map((item) => ({ ...item, position: item.position + 8, repeat: 2 }));
  again[2]!.conflicts = ["wrong_place", "missed"];
  again[2]!.marks = ["wrong_place"];
  data.trials.push(...again);
  const calls = open(`#evaluate/comparisons/${ID}`, { data });
  const select = (name: string) => fireEvent.click(screen.getByRole("radio", { name }));
  await screen.findByRole("button", { name: "A, Expected errors found: 1 of 4 (25%)" });
  select("Long");
  expect(screen.getByText("Showing 1 of 4 texts and 4 of 16 trials.")).toBeTruthy();
  select("2");
  expect(screen.getByText("Showing 1 of 4 texts and 2 of 16 trials.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "B, Refused answers: 1 of 1 (100%)" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /A, Expected errors found/ })).toBeNull();
  press("A, Expected errors marked in the wrong place: 1 of 2 (50%)");
  press(/^TR-03: .*repeat 2$/);
  await screen.findByRole("region", { name: "Result A: model-one, repeat 2" });
  expect(screen.getByRole("region", { name: "Result B: model-two, repeat 2" })).toBeTruthy();
  expect(screen.queryByRole("region", { name: /Result .*repeat 1/ })).toBeNull();
  expect(writes(calls)).toEqual([]);
  press("False");
  await screen.findByText(/^Marked false by ada/);
  expect(writes(calls).map((call) => call.path)).toEqual([`${BASE}/runs/${ID}/trials/11/findings/1/mark`]);
  select("Short");
  expect(screen.queryByRole("region", { name: "Text and expected result" })).toBeNull();
  expect(screen.queryByRole("region", { name: "A: Expected errors marked in the wrong place" })).toBeNull();
  press("Show matching texts");
  const list = screen.getByRole("region", { name: "Matching texts" });
  expect(within(list).getAllByRole("button")).toHaveLength(3);
  expect(within(list).queryByText(/TR-03/)).toBeNull();
  select("All lengths");
  select("All repeats");
  expect(screen.getByText("Showing 4 of 4 texts and 16 of 16 trials.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "A, Expected errors found: 1 of 4 (25%)" })).toBeTruthy();
  expect(writes(calls)).toHaveLength(1);
});

it("shows the planned calls and sends the plan once", async () => {
  const calls = open("#evaluate");
  fireEvent.click(await screen.findByRole("link", { name: "Comparisons" }));
  await screen.findByText(/^52 model calls planned: 52 texts × 1 model × 1 repeat\./);
  expect(screen.getByText(/A text from Single text is never stored/)).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: "model-two" }));
  expect(screen.getByRole("checkbox", { name: "model-three" }).getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(screen.getByRole("radio", { name: "3" }));
  await screen.findByText(/^312 model calls planned: 52 texts × 2 models × 3 repeats\./);
  expect(writes(calls)).toEqual([]);

  press("Start run");
  await waitFor(() => expect(window.location.hash).toBe(`#evaluate/comparisons/${NEXT}`));
  expect(writes(calls)).toEqual([
    {
      method: "POST",
      path: `${BASE}/runs`,
      csrf: "synthetic-csrf",
      body: {
        set_id: "set",
        set_version: "1.0.0",
        capability_version: "0.1.0",
        models: ["model-one", "model-two"],
        repeats: 3,
      },
    },
  ]);
  expect(await screen.findByText(/0 of 8 calls finished/)).toBeTruthy();
});

it("blocks a glossary run when only drafts or versions in another language exist", async () => {
  const calls = open("#evaluate/comparisons", { published: false });
  fireEvent.click(await screen.findByRole("radio", { name: "0.2.0 with terminology" }));
  await screen.findByText(/Publish a glossary for Evaluate/);
  expect(screen.getByRole("button", { name: "Start run" })).toHaveProperty("disabled", true);
  expect(writes(calls)).toEqual([]);
});

it("pins the published Evaluate glossary and keeps it for a repeat", async () => {
  const calls = open("#evaluate/comparisons");
  fireEvent.click(await screen.findByRole("radio", { name: "0.2.0 with terminology" }));
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Evaluate glossary" }).textContent).toBe("terms@2"));
  await waitFor(() => expect(screen.getByRole("button", { name: "Start run" })).toHaveProperty("disabled", false));
  press("Start run");
  await screen.findByRole("button", { name: "Cancel run" });
  expect(screen.getByText("Evaluate glossary")).toBeTruthy();
  expect(writes(calls)[0]?.body).toMatchObject({ capability_version: "0.2.0", glossary: "terms@2" });
  press("Cancel run");
  await screen.findByRole("button", { name: "Run the same plan again" });
  press("Run the same plan again");
  await waitFor(() => expect(writes(calls)).toHaveLength(3));
  expect(writes(calls)[2]?.body).toMatchObject({ capability_version: "0.2.0", glossary: "terms@2" });
});

it("keeps terminology out of contradiction rates and counts editorial marks separately", () => {
  const data = report();
  data.run = { ...run, capability_version: "0.2.0", glossary: "terms@2" };
  data.trials[0] = trial(1, "A", "TR-01", {
    marks: ["terminology"],
    terminology: "limit_reached",
    reviews: [{ finding: 1, verdict: "false", marked_by: "user:ada", marked_at: "2026-01-01T00:00:00Z" }],
  });
  const rows = Object.fromEntries(measures(data, "A").map(({ key, value, total }) => [key, [value, total]]));
  expect(rows.clean).toEqual([1, 2]);
  expect(rows.false).toEqual([1, 2]);
  expect(rows.terms).toEqual([1, undefined]);
  expect(rows["term-false"]).toEqual([1, undefined]);
  expect(rows["term-limit"]).toEqual([1, 4]);
  expect(rows["person-false"]).toEqual([0, undefined]);
});

it("says which model of a report had thinking on, and reads reports without the setting", async () => {
  const thinking = { model: "model-one", max_tokens: 8192, max_seconds: 300 };
  const data = report();
  // A gateway from before the setting sent no such field.
  const { thinking: _, ...plain } = run.targets[0]!;
  data.run = { ...run, targets: [plain as (typeof run.targets)[0], { ...run.targets[1]!, thinking }] };
  open(`#evaluate/comparisons/${ID}`, { data });
  expect(await screen.findByText("On. Runs model-one with thinking, up to 8192 output tokens and 300 seconds per call.")).toBeTruthy();
  expect(screen.getByText("Off")).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: "A: model-one" })).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: "B: model-two (thinking on)" })).toBeTruthy();
  const list = await screen.findByRole("table", { name: "Earlier runs" });
  expect(list.textContent).toContain("B: model-two (thinking on)");
});

it("leads from a number to the text, the expected result and both answers", async () => {
  const calls = open(`#evaluate/comparisons/${ID}`);
  const number = await screen.findByRole("button", { name: "A, Expected errors missed: 1 of 2 (50%)" });
  expect(screen.getByRole("button", { name: "B, Refused answers: 1 of 4 (25%)" })).toBeTruthy();
  expect(screen.getAllByText(/confirmed by the engine as B:tag/)).toHaveLength(1);
  fireEvent.click(number);
  const list = screen.getByRole("region", { name: "A: Expected errors missed" });
  fireEvent.click(within(list).getByRole("button", { name: /^TR-03/ }));

  const text = await screen.findByRole("region", { name: "Text and expected result" });
  expect(text.textContent).toContain(BODY);
  expect(within(text).getAllByText("“40 stant” · “45 stant”")).toHaveLength(2);
  const a = screen.getByRole("region", { name: "Result A: model-one" });
  expect([...a.querySelectorAll("mark")].map((mark) => mark.textContent)).toEqual(["40 stantA1", "45 stantA1"]);
  expect(a.textContent).toContain("Matches an expected error");
  expect(a.textContent).toContain("Missed: expected error 2");
  expect(screen.getByRole("region", { name: "Result B: model-two" }).textContent).toContain("quotes something that is not in the text. (QUOTE_NOT_FOUND)");

  // A mark is stored with its author. Pressing it again removes it.
  const pressed = (state: string) =>
    waitFor(() => expect(screen.getByRole("button", { name: "False" }).getAttribute("aria-pressed")).toBe(state));
  press("False");
  expect(await screen.findByText(/^Marked false by ada, Dec 24, 2026/)).toBeTruthy();
  await pressed("true");
  expect(await screen.findByRole("button", { name: "A, Marked false by a person: 1" })).toBeTruthy();
  await waitFor(() => expect((screen.getByRole("button", { name: "False" }) as HTMLButtonElement).disabled).toBe(false));
  press("False");
  await pressed("false");
  expect(writes(calls).map(({ path, body }) => [path.replace(`${BASE}/runs/${ID}`, ""), body])).toEqual([
    ["/trials/3/findings/1/mark", { verdict: "false" }],
    ["/trials/3/findings/1/mark", { verdict: null }],
  ]);
});

it("shows why a run waits and cancels it", async () => {
  const data = report();
  data.run = { ...run, state: "running", waiting: "normal_work", finished: 3, finished_at: null };
  const calls = open(`#evaluate/comparisons/${ID}`, { data });
  expect((await screen.findByText(/3 of 8 calls finished/)).textContent).toContain("normal work goes first");
  expect(screen.queryByRole("button", { name: "Run the same plan again" })).toBeNull();
  press("Cancel run");
  expect((await screen.findByText(/Cancelled by deniz/)).textContent).toContain("finished part only");
  expect(writes(calls).map((call) => call.path)).toEqual([`${BASE}/runs/${ID}/cancel`]);
});

it("repeats the same plan as a new run", async () => {
  const calls = open(`#evaluate/comparisons/${ID}`);
  fireEvent.click(await screen.findByRole("radio", { name: "Short" }));
  expect(screen.queryByRole("radiogroup", { name: "Repeat" })).toBeNull();
  expect(screen.getByText("Showing 3 of 4 texts and 6 of 8 trials.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "A, Clean texts with a false warning: 1 of 2 (50%)" })).toBeTruthy();
  press("Run the same plan again");
  await waitFor(() => expect(window.location.hash).toBe(`#evaluate/comparisons/${NEXT}`));
  expect(writes(calls)[0]!.body).toMatchObject({ models: ["model-one", "model-two"], set_version: "1.0.0", repeats: 1 });
  expect(await screen.findByRole("radio", { name: "All lengths", checked: true })).toBeTruthy();
});

it("lets only an administrator delete a run, after a second question", async () => {
  const calls = open(`#evaluate/comparisons/${ID}`, { role: "admin" });
  fireEvent.click(await screen.findByRole("button", { name: "Delete run" }));
  expect(writes(calls)).toEqual([]);
  press("Delete permanently");
  expect(await screen.findByText("No run has been started yet.")).toBeTruthy();
  expect(window.location.hash).toBe("#evaluate/comparisons");
  expect(writes(calls).map(({ method, path }) => [method, path])).toEqual([["DELETE", `${BASE}/runs/${ID}`]]);
});

it("hides deletion from an operator and explains an unknown run", async () => {
  open(`#evaluate/comparisons/${ID}`);
  await screen.findByRole("button", { name: "Run the same plan again" });
  expect(screen.queryByRole("button", { name: "Delete run" })).toBeNull();
  window.location.hash = `#evaluate/comparisons/${NEXT}`;
  expect(await screen.findByText(/This run does not exist/)).toBeTruthy();
});
