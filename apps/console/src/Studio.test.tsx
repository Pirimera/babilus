import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { expect, it, vi } from "vitest";

import { App } from "./App";
import type { Role } from "./api";

const BASE = "/v1/admin/playground/capabilities/";
const BRIEF = "publishing.brief";
const CHECK = "publishing.proofread";
const ID = "a8bcea3a-6379-431c-b656-9484b2878257";
const MODEL = "local-one";
const first = {
  status: "draft",
  items: [
    { claim: "Atölye 10 Mayıs'ta açılacak.", evidence: ["source-2@1"] },
  ],
  missing: [],
};
const report = {
  status: "complete",
  document_revision: ID,
  checks: { consistency: { status: "complete", fields: ["body"] }, terminology: { status: "not_configured", fields: [] } },
  glossary: null,
  findings: [],
};

type Scenario = {
  role?: Role;
  brief?: unknown;
  proof?: unknown;
  wrongModel?: boolean;
  block?: "brief" | "proof" | "handoff";
  denial?: string;
  wait?: Promise<void>;
};

function open(scenario: Scenario = {}) {
  window.history.replaceState(null, "", "/#studio");
  const posts: { path: string; csrf: string; body: unknown; signal: AbortSignal }[] = [];
  const previews: string[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
    if (path === "/v1/console/session") {
      return Response.json({ user: { id: "pilot", role: scenario.role ?? "operator", username: "pilot" }, csrf_token: "csrf" });
    }
    if (path === "/ready") return Response.json({ ready: true, device_profile: "local", dependencies: {} });
    const brief = path.startsWith(BASE + BRIEF + "/");
    const capability_id = brief ? BRIEF : CHECK;
    const version = brief ? "0.1.0" : "0.2.0";
    if (path === BASE + capability_id + "/versions/" + version) {
      previews.push(path);
      const allowed = scenario.block !== (brief ? "brief" : "proof") && !(scenario.block === "handoff" && posts.length);
      return Response.json({
        capability_id, version, execution: "local", external_allowed: false,
        targets: [{ model: MODEL, allowed, thinking: null }, { model: "blocked", allowed: false, thinking: null }],
      });
    }
    if (path !== BASE + capability_id + "/run" || init.method !== "POST") throw Error(path);
    posts.push({ path, csrf: new Headers(init.headers).get("X-CSRF-Token")!, body: JSON.parse(String(init.body)), signal: init.signal! });
    if (scenario.denial === capability_id) {
      return Response.json({ detail: { error: { code: "TARGET_NOT_ALLOWED", message: "raw refusal" } } }, { status: 403 });
    }
    // Simulate a late response even if the tab aborted the request.
    if (brief) await scenario.wait;
    return Response.json({
      model: scenario.wrongModel ? "other" : MODEL,
      duration_ms: 950,
      result: {
        capability_id, version, run_id: ID, locale: "tr", review_status: "required",
        decision: { execution: "local", external_actions: false },
        output: brief ? (scenario.brief ?? first) : (scenario.proof ?? report),
      },
    });
  });
  render(
    <StrictMode>
      <QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>
    </StrictMode>,
  );
  return { posts, previews };
}

const button = (name: string) => screen.getByRole("button", { name });
async function run() {
  await screen.findByText(MODEL);
  fireEvent.click(button("Load example"));
  fireEvent.click(button("Run workflow"));
}

it("runs both ordinary calls in order and links the second input to the first run", async () => {
  const { posts, previews } = open({ role: "admin" });
  await run();
  await screen.findByText("Consistency check complete.");
  expect(posts.map((call) => call.path)).toEqual([BASE + BRIEF + "/run", BASE + CHECK + "/run"]);
  expect(posts.map((call) => call.csrf)).toEqual(["csrf", "csrf"]);
  expect(posts[0].body).toEqual({
    model: MODEL,
    run: {
      locale: "tr", version: "0.1.0", input: {},
      sources: [
        { ref: "source-1@1", text: "Atölye 8 Mayıs'ta açılacak." },
        { ref: "source-2@1", text: "Önceki duyurudaki tarih değişti. Atölye 10 Mayıs'ta açılacak." },
      ],
    },
  });
  expect(posts[1].body).toEqual({
    model: MODEL,
    run: {
      version: "0.2.0", locale: "tr",
      input: { language: "tr", document_revision: ID, body: "Atölye 10 Mayıs'ta açılacak." },
    },
  });
  expect(previews.at(-1)).toBe(BASE + CHECK + "/versions/0.2.0");
  expect(screen.getByText(/Terms were not checked/)).toBeTruthy();
  fireEvent.click(button("Show source-2@1"));
  expect(document.activeElement).toBe(screen.getByLabelText("source-2@1"));
  expect(window.location.hash).toBe("#studio");
  expect(window.localStorage.length + window.sessionStorage.length).toBe(0);
  fireEvent.change(screen.getByLabelText("source-1@1"), { target: { value: "Yeni duyuru" } });
  expect(screen.queryByText("Checked draft")).toBeNull();
  expect(screen.queryByText(first.items[0].claim)).toBeNull();
});

it("does not preview or run either step for viewers", async () => {
  const { previews, posts } = open({ role: "viewer" });
  await screen.findByText("Gateway is ready");
  expect(screen.queryByRole("link", { name: "Studio" })).toBeNull();
  expect(previews).toHaveLength(0);
  expect(posts).toHaveLength(0);
});

it.each(["brief", "proof"] as const)("requires a common approved model when %s is blocked", async (block) => {
  const { posts } = open({ block });
  await screen.findByText(/No local model is approved/);
  fireEvent.click(button("Load example"));
  expect(button("Run workflow")).toHaveProperty("disabled", true);
  expect(posts).toHaveLength(0);
});

it.each([
  [{ block: "handoff" }, 1],
  [{ denial: BRIEF }, 1],
  [{ denial: CHECK }, 2],
] as const)("stops on access loss without a fallback or retry %j", async (scenario, count) => {
  const { posts } = open(scenario);
  await run();
  expect((await screen.findByRole("alert")).textContent).toContain("no longer approved");
  expect(posts).toHaveLength(count);
  expect(screen.queryByText("Checked draft")).toBeNull();
  expect(screen.queryByText(first.items[0].claim) !== null).toBe(!("denial" in scenario && scenario.denial === BRIEF));
});

it.each([
  [{ status: "insufficient_evidence", items: [], missing: ["Tarih"] }, /do not support a draft/],
  [{ ...first, status: "review_required", missing: ["Tarih"] }, /Review the missing evidence/],
  [{ ...first, items: [{ claim: "Atölye 8 Mayıs'ta açılacak.", evidence: ["source-2@1"] }] }, /did not match this step/],
  [{ ...first, items: [{ claim: "Tarih uydurma.", evidence: ["source-1@1"] }] }, /did not match this step/],
  [{ ...first, items: [{ claim: "Haber", evidence: ["unknown@1"] }] }, /did not match this step/],
  [{ ...first, items: [{ claim: "Haber\0", evidence: ["source-1@1"] }] }, /did not match this step/],
  [{ ...first, missing: ["Tarih"] }, /did not match this step/],
] as const)("does not forward an incomplete or invalid brief %#", async (brief, text) => {
  const { posts } = open({ brief });
  await run();
  await screen.findByText(text);
  expect(posts).toHaveLength(1);
});

it("does not truncate or forward a supported draft over the body limit", async () => {
  const items = Array.from({ length: 4 }, (_, i) => ({
    claim: String(i).repeat(4096), evidence: [`source-${i + 1}@1`],
  }));
  const { posts } = open({ brief: { ...first, items } });
  await screen.findByText(MODEL);
  fireEvent.click(button("Load example"));
  fireEvent.click(button("Add source"));
  fireEvent.click(button("Add source"));
  for (const item of items) {
    fireEvent.change(screen.getByLabelText(item.evidence[0]), { target: { value: item.claim } });
  }
  fireEvent.click(button("Run workflow"));
  await screen.findByText(/exceeds 16,384/);
  expect(posts).toHaveLength(1);
});

it("drops a response from a different model", async () => {
  const { posts } = open({ wrongModel: true });
  await run();
  expect((await screen.findByRole("alert")).textContent).toContain("could not confirm");
  expect(posts).toHaveLength(1);
});

it.each([
  { document_revision: "other" },
  { status: "partial" },
  { findings: [{ kind: "terminology", reason: "Term", spans: [{ field: "body", start: 0, end: 6, text: "absent" }] }] },
])("rejects a mismatched draft, status or passage %#", async (changes) => {
  open({ proof: { ...report, ...changes } });
  await run();
  expect((await screen.findByRole("alert")).textContent).toContain("did not match this step");
  expect(screen.queryByText("Checked draft")).toBeNull();
});

it("shows the incomplete terminology check and lets a reviewer mark a finding", async () => {
  open({ proof: {
    ...report, glossary: "terms@1", status: "partial",
    checks: { ...report.checks, terminology: { status: "limit_reached", fields: ["body"] } },
    findings: [{
      kind: "terminology", severity: "minor", action: "review", reason: "Terimi denetleyin.", replacement: null,
      spans: [{ field: "body", start: 0, end: 6, text: "Atölye" }],
    }],
  } });
  await run();
  await screen.findByText(/Partial report/);
  expect(screen.getByText(/terms@1/).textContent).toContain("incomplete");
  fireEvent.click(button("False"));
  expect(button("False").getAttribute("aria-pressed")).toBe("true");
});

it.each(["stop", "leave"])("cancels the handoff on %s even when the first response arrives late", async (action) => {
  let finish!: () => void;
  const wait = new Promise<void>((resolve) => { finish = resolve; });
  const { posts } = open({ wait });
  await run();
  await screen.findByText("Reading the sources…");
  if (action === "stop") fireEvent.click(button("Stop workflow"));
  else await act(async () => { window.location.hash = "#overview"; });
  await waitFor(() => expect(posts[0].signal.aborted).toBe(true));
  await act(async () => finish());
  expect(posts).toHaveLength(1);
  expect(screen.queryByText(first.items[0].claim)).toBeNull();
});

it("measures Unicode characters, requires all sources and limits the count to eight", async () => {
  open();
  await screen.findByText(MODEL);
  const input = screen.getByLabelText("source-1@1");
  const edit = (value: string) => fireEvent.change(input, { target: { value } });
  edit("🗞".repeat(4096));
  expect(button("Run workflow")).toHaveProperty("disabled", false);
  edit("🗞".repeat(4097));
  expect(button("Run workflow")).toHaveProperty("disabled", true);
  edit("Tek kaynak");
  for (let index = 1; index < 8; index++) fireEvent.click(button("Add source"));
  expect(button("Add source")).toHaveProperty("disabled", true);
  expect(button("Run workflow")).toHaveProperty("disabled", true);
  fireEvent.click(button("Remove source-2@1"));
  expect(button("Add source")).toHaveProperty("disabled", false);
});
