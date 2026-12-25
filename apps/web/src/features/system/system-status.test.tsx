import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SystemStatus } from "./system-status";

const healthy = {
  status: "ok",
  checks: {
    database: { status: "ok", detail: null },
    pgvector: { status: "ok", detail: "version 0.8.0" },
    migrations: { status: "ok", detail: "at 0001" },
  },
};

function respond(routes: Record<string, { status: number; body: unknown }>) {
  const fn = vi.fn((url: string) => {
    const route = routes[url];
    if (!route) return Promise.reject(new TypeError("Failed to fetch"));
    return Promise.resolve(
      new Response(JSON.stringify(route.body), { status: route.status, headers: { "X-Request-ID": "req-abcdef12" } }),
    );
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderStatus() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SystemStatus />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SystemStatus", () => {
  it("shows every check as operational when the API is ready", async () => {
    respond({
      "/api/health/ready": { status: 200, body: healthy },
      "/api/health": { status: 200, body: { status: "ok", service: "knowflow-api", version: "0.1.0" } },
    });
    renderStatus();

    expect(await screen.findByText("All systems operational")).toBeInTheDocument();
    expect(within(screen.getByTestId("check-pgvector")).getByText("version 0.8.0")).toBeInTheDocument();
    expect(screen.getAllByText("Operational")).toHaveLength(3);
    expect(await screen.findByText(/API version 0\.1\.0/)).toBeInTheDocument();
  });

  it("shows which dependency is failing when degraded (HTTP 503)", async () => {
    respond({
      "/api/health/ready": {
        status: 503,
        body: { ...healthy, status: "degraded", checks: { ...healthy.checks, migrations: { status: "error", detail: "no migrations applied" } } },
      },
      "/api/health": { status: 200, body: { status: "ok", service: "knowflow-api", version: "0.1.0" } },
    });
    renderStatus();

    expect(await screen.findByText("Some services need attention")).toBeInTheDocument();
    const row = screen.getByTestId("check-migrations");
    expect(within(row).getByText("Problem")).toBeInTheDocument();
    expect(within(row).getByText("no migrations applied")).toBeInTheDocument();
  });

  it("shows a clear alert with the request ID when the API returns an error", async () => {
    respond({
      "/api/health/ready": {
        status: 500,
        body: { error: { code: "INTERNAL_ERROR", message: "Something went wrong. Please try again.", request_id: "req-99999999" } },
      },
    });
    renderStatus();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong. Please try again.");
    expect(alert).toHaveTextContent("req-99999999");
  });

  it("refreshes on demand", async () => {
    const fetchMock = respond({
      "/api/health/ready": { status: 200, body: healthy },
      "/api/health": { status: 200, body: { status: "ok", service: "knowflow-api", version: "0.1.0" } },
    });
    renderStatus();
    await screen.findByText("All systems operational");
    const before = fetchMock.mock.calls.filter(([url]) => url === "/api/health/ready").length;

    await userEvent.click(screen.getByRole("button", { name: /refresh/i }));
    await vi.waitFor(() =>
      expect(fetchMock.mock.calls.filter(([url]) => url === "/api/health/ready").length).toBe(before + 1),
    );
  });
});
