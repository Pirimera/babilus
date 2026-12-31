import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { App } from "./App";

type Call = { method: string; path: string; headers: Record<string, string>; body: unknown };
type Answer = Response | (() => Response);

const TOKEN = "t".repeat(43);
const PASSWORD = "synthetic long phrase";

const session = {
  user: { id: "0190", username: "deniz", role: "operator" },
  csrf_token: "synthetic-csrf",
  idle_expires_at: "2026-01-01T00:30:00Z",
  expires_at: "2026-01-01T12:00:00Z",
};
const ready = {
  ready: true,
  device_profile: "vps-cpu",
  maintenance_mode: false,
  dependencies: { redis: "ok", postgres: "ok" },
};
const enrollment = {
  username: "deniz",
  totp_secret: "ABCDEFGHIJKLMNOP",
  otpauth_uri: "otpauth://totp/Babilus:deniz?secret=ABCDEFGHIJKLMNOP&issuer=Babilus",
  expires_at: "2026-01-02T00:00:00Z",
};

const refuse = (status: number, code: string, headers?: Record<string, string>) => () =>
  Response.json({ detail: { error: { code, message: `raw ${code}` } } }, { status, headers });
const signedOut = refuse(401, "UNAUTHORIZED");
const empty = () => new Response(null, { status: 204 });

/** Serves `answers` by "METHOD path" and returns the calls it received. */
function open(answers: Record<string, Answer>, hash = "") {
  window.history.replaceState(null, "", `/${hash}`);
  const calls: Call[] = [];
  const all: Record<string, Answer> = {
    "GET /v1/console/session": signedOut,
    "GET /ready": () => Response.json(ready),
    "GET /v1/admin/health/detail": () => Response.json({}),
    ...answers,
  };
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    calls.push({
      method,
      path,
      headers: (init.headers ?? {}) as Record<string, string>,
      body: init.body ? JSON.parse(String(init.body)) : undefined,
    });
    const answer = all[`${method} ${path}`];
    if (!answer) throw new TypeError(`Unexpected ${method} ${path}`);
    return typeof answer === "function" ? answer() : answer;
  });
  const client = new QueryClient();
  render(
    <StrictMode>
      <QueryClientProvider client={client}>
        <App />
      </QueryClientProvider>
    </StrictMode>,
  );
  return Object.assign(calls, { client });
}

const type = (label: string, value: string) => fireEvent.input(screen.getByLabelText(label), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const sent = (calls: Call[], method: string, path: string) =>
  calls.filter((call) => call.method === method && call.path === path);

async function fillSignIn() {
  await screen.findByRole("button", { name: "Sign in" });
  type("Username", "Deniz ");
  type("Password", PASSWORD);
  type("Authenticator code", "123456");
  await waitFor(() => expect(screen.getByRole("button", { name: "Sign in" })).toHaveProperty("disabled", false));
  press("Sign in");
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

it("signs in, then signs out with the CSRF token", async () => {
  const calls = open({
    "POST /v1/console/session": () => Response.json(session, { status: 201 }),
    "DELETE /v1/console/session": empty,
  });
  await fillSignIn();

  expect(await screen.findByText("Gateway is ready")).toBeTruthy();
  expect(screen.getByText("deniz")).toBeTruthy();
  expect(screen.getByText("operator")).toBeTruthy();
  expect(sent(calls, "POST", "/v1/console/session")[0]?.body).toEqual({
    username: "deniz",
    password: PASSWORD,
    code: "123456",
  });
  expect(window.localStorage.length + window.sessionStorage.length).toBe(0);

  press("Sign out");
  expect(await screen.findByRole("button", { name: "Sign in" })).toBeTruthy();
  expect(sent(calls, "DELETE", "/v1/console/session")[0]?.headers["X-CSRF-Token"]).toBe("synthetic-csrf");
});

it.each([
  ["INVALID_CREDENTIALS", 401, undefined, "password or code is wrong"],
  ["SIGN_IN_LIMITED", 429, { "Retry-After": "121" }, "Try again in 3 minutes"],
  ["ORIGIN_REJECTED", 403, undefined, `Add ${window.location.origin} to CONSOLE_ORIGIN`],
  ["AUTH_BACKEND_UNAVAILABLE", 503, undefined, "unavailable right now"],
])("explains %s and clears the used code", async (code, status, headers, text) => {
  open({ "POST /v1/console/session": refuse(status, code, headers) });
  await fillSignIn();
  expect((await screen.findByRole("alert")).textContent).toContain(text);
  expect(screen.getByLabelText("Authenticator code")).toHaveProperty("value", "");
  expect(screen.getByLabelText("Password")).toHaveProperty("value", PASSWORD);
});

it("keeps the session on screen when sign-out fails", async () => {
  open({
    "GET /v1/console/session": () => Response.json(session),
    "DELETE /v1/console/session": refuse(503, "AUTH_BACKEND_UNAVAILABLE"),
  });
  await screen.findByText("Gateway is ready");
  press("Sign out");
  expect((await screen.findByRole("alert")).textContent).toContain("You are still signed in");
  expect(screen.getByText("deniz")).toBeTruthy();
});

it("does not show the sign-in form when the session cannot be checked", async () => {
  open({ "GET /v1/console/session": () => new Response("Bad gateway", { status: 502 }) });
  expect((await screen.findByRole("alert")).textContent).toContain("HTTP 502");
  expect(screen.queryByLabelText("Password")).toBeNull();
});

it("sets up an account from a link and hides the token", async () => {
  const calls = open(
    { "POST /v1/console/setup": () => Response.json(enrollment), "POST /v1/console/setup/complete": empty },
    `#setup=${TOKEN}`,
  );
  expect(await screen.findByText("Set up deniz")).toBeTruthy();
  expect(window.location.hash).toBe("#setup");
  expect(screen.getByText("ABCD EFGH IJKL MNOP")).toBeTruthy();
  expect(screen.getByTitle("Authenticator QR code")).toBeTruthy();

  type("New password", PASSWORD);
  type("Repeat the password", "another long phrase");
  type("Authenticator code", "123456");
  await waitFor(() => expect(screen.getByRole("button", { name: "Finish setup" })).toHaveProperty("disabled", false));
  press("Finish setup");
  expect((await screen.findByRole("alert")).textContent).toContain("passwords are different");
  expect(sent(calls, "POST", "/v1/console/setup/complete")).toEqual([]);

  type("Repeat the password", PASSWORD);
  press("Finish setup");
  expect((await screen.findByRole("status")).textContent).toContain("The account deniz is ready");
  expect(screen.getByLabelText("Username")).toHaveProperty("value", "deniz");
  expect(sent(calls, "POST", "/v1/console/setup/complete")[0]?.body).toEqual({
    setup_token: TOKEN,
    password: PASSWORD,
    code: "123456",
  });
  expect(window.location.hash).toBe("");
});

it("asks for a complete token and explains an expired one", async () => {
  const calls = open({ "POST /v1/console/setup": refuse(401, "INVALID_SETUP_TOKEN") }, "#setup");
  type("Setup token", "short");
  press("Continue");
  expect((await screen.findByRole("alert")).textContent).toContain("43 characters");
  expect(sent(calls, "POST", "/v1/console/setup")).toEqual([]);

  type("Setup token", TOKEN);
  press("Continue");
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("Ask an administrator"));
});

it("shows the reason when the gateway answers but is not ready", async () => {
  open({
    "GET /v1/console/session": () => Response.json(session),
    "GET /ready": () =>
      Response.json({ ...ready, ready: false, dependencies: { redis: "down", postgres: "ok" } }, { status: 503 }),
  });
  expect(await screen.findByText("Gateway is not ready")).toBeTruthy();
  expect(screen.getByText("redis: down")).toBeTruthy();
});

it("reports a proxy error instead of an empty page", async () => {
  open({
    "GET /v1/console/session": () => Response.json(session),
    "GET /ready": () => new Response("Bad gateway", { status: 502 }),
  });
  expect((await screen.findByRole("alert")).textContent).toContain("HTTP 502");
});

it("returns to sign-in when the session ends and drops loaded data", async () => {
  let active = true;
  const client = open({ "GET /v1/console/session": () => (active ? Response.json(session) : signedOut()) }).client;
  await screen.findByText("Gateway is ready");
  expect(client.getQueryData(["ready"])).toBeTruthy();

  active = false;
  await client.refetchQueries({ queryKey: ["session"] });
  expect(await screen.findByRole("button", { name: "Sign in" })).toBeTruthy();
  expect(client.getQueryData(["ready"])).toBeUndefined();
});
it("loads public status without a session or administrative requests and never retains stale success", async () => {
  let available = true;
  const calls = open({
    "GET /v1/console/status": () => available
      ? Response.json({ state: "operational", storage_available: true, queue_available: true })
      : new Response("private gateway detail", { status: 502 }),
  }, "status");
  await screen.findByText("Core services operational");
  expect(screen.getByRole("link", { name: "Open Console" }).getAttribute("href")).toBe("/");
  available = false;
  press("Refresh");
  await screen.findByText("Status unavailable");
  expect(screen.queryByText("Core services operational")).toBeNull();
  expect(screen.queryByText(/private gateway/)).toBeNull();
  expect(calls.every((c) => c.method === "GET" && c.path === "/v1/console/status")).toBe(true);
});

it.each([
  ["maintenance", true, "Maintenance in progress"],
  ["disrupted", false, "Service disruption"],
  ["operational", false, "Status unavailable"],
] as const)("reports %s with queue available %s on direct status navigation", async (state, queue, title) => {
  open({ "GET /v1/console/status": () => Response.json({
    state, storage_available: true, queue_available: queue, device_profile: "private-detail",
  }) }, "status/");
  await screen.findByText(title);
  expect(screen.queryByText("private-detail")).toBeNull();
  expect(screen.queryByRole("button", { name: "Sign in" })).toBeNull();
});

it("links to public status before sign-in", async () => {
  open({});
  const status = await screen.findByRole("link", { name: "System status" });
  expect(status.getAttribute("href")).toBe("/status");
});
