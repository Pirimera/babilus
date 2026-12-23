import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { App } from "./App";

function show(response: Response) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
  render(
    <QueryClientProvider client={new QueryClient()}>
      <App />
    </QueryClientProvider>,
  );
}

const body = {
  ready: true,
  device_profile: "vps-cpu",
  maintenance_mode: false,
  dependencies: { redis: "ok", postgres: "ok" },
};

it("shows a ready gateway and its dependencies", async () => {
  show(Response.json(body));
  expect(await screen.findByText("Gateway is ready")).toBeTruthy();
  expect(screen.getByText("postgres: ok")).toBeTruthy();
});

it("shows the reason when the gateway answers but is not ready", async () => {
  show(Response.json({ ...body, ready: false, dependencies: { redis: "down", postgres: "ok" } }, { status: 503 }));
  expect(await screen.findByText("Gateway is not ready")).toBeTruthy();
  expect(screen.getByText("redis: down")).toBeTruthy();
});

it("reports a proxy error instead of an empty page", async () => {
  show(new Response("Bad gateway", { status: 502 }));
  expect((await screen.findByRole("alert")).textContent).toContain("HTTP 502");
});
