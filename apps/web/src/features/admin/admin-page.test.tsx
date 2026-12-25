import type { AdminOverviewOut, WorkspaceOut } from "@knowflow/shared";
import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { formatBytes, formatShare } from "@/lib/format";
import { json, renderWithQuery, stubApi } from "@/test/render";

import { AdminPage } from "./admin-page";
import { axisMax } from "./questions-chart";

const workspace: WorkspaceOut = {
  id: "w1", name: "Acme", slug: "acme", role: "admin", member_count: 1, is_demo: false, created_at: "2026-01-01T00:00:00Z",
};
const overview: AdminOverviewOut = {
  window_days: 30,
  documents: { total: 4, by_status: { uploaded: 0, queued: 0, processing: 0, indexed: 3, failed: 1 }, passages: 12, storage_bytes: 2048 },
  processing: {
    jobs_by_status: { succeeded: 3, dead: 1 },
    jobs_retried: 2,
    recent_failures: [{ id: "d9", title: "Scan", error_message: "No text was found.", updated_at: "2026-01-01T00:00:00Z" }],
  },
  usage: {
    questions: 4, answered: 3, insufficient: 1, active_people: 1, input_tokens: 1200, output_tokens: 90,
    by_day: [{ day: "2026-01-01", questions: 0 }, { day: "2026-01-02", questions: 4 }], retrieval_p50_ms: 12, retrieval_p95_ms: 30,
  },
  ai: [{ operation: "generate", calls: 4, failures: 1, p50_ms: 800, p95_ms: 1500 }],
  feedback: { positive: 0, negative: 0 },
};

afterEach(() => vi.unstubAllGlobals());

describe("AdminPage", () => {
  it("shows real numbers and says when nothing was measured", async () => {
    stubApi({
      "GET /api/workspaces/w1/admin/overview": () => json(200, overview),
      "GET /api/workspaces/w1/admin/evaluations?limit=5": () => json(200, []),
      "GET /api/workspaces/w1/feedback?limit=10": () => json(200, { total: 0, items: [] }),
    });
    renderWithQuery(<AdminPage workspace={workspace} />);
    expect(await screen.findByText("75%")).toBeInTheDocument();
    expect(screen.getByText("n/a")).toBeInTheDocument(); // no ratings is not "0% good"
    expect(screen.getByRole("link", { name: "Scan" })).toHaveAttribute("href", "/w/w1/documents/d9");
    expect(screen.getByRole("row", { name: /Answer writing 4 1 800 ms 1,500 ms/ })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /Jan 2 4/, hidden: true })).toBeInTheDocument();
    expect(await screen.findByText(/No evaluation has been run yet/)).toBeInTheDocument();
  });

  it("asks the server for nothing when a member opens it", () => {
    const fetchMock = stubApi({
      "GET /api/workspaces/w1/admin/overview": () => json(403, {}),
    });
    renderWithQuery(<AdminPage workspace={{ ...workspace, role: "member" }} />);
    expect(screen.getByText(/Only owners and admins/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("numbers", () => {
  it("are rounded for reading", () => {
    expect([1, 3, 5, 11, 41, 250].map(axisMax)).toEqual([2, 4, 10, 20, 100, 400]);
    expect([512, 2048, 5_242_880].map(formatBytes)).toEqual(["512 B", "2.0 KB", "5.0 MB"]);
    expect([null, 0, 0.978].map(formatShare)).toEqual(["n/a", "0%", "98%"]);
  });
});
