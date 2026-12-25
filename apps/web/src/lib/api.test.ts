import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiDelete, apiGet, apiPatch, apiPost } from "./api";

function mockFetch(status: number, body: unknown, headers: Record<string, string> = {}) {
  const fn = vi.fn().mockResolvedValue(
    new Response(body === undefined ? "not json" : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json", ...headers },
    }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("apiGet", () => {
  it("calls the same-origin /api path with credentials and returns JSON", async () => {
    const fetchMock = mockFetch(200, { status: "ok" });
    await expect(apiGet("/health")).resolves.toEqual({ status: "ok" });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/health",
      expect.objectContaining({ method: "GET", credentials: "same-origin" }),
    );
  });

  it("turns the error envelope into an ApiError with code and request ID", async () => {
    mockFetch(404, { error: { code: "NOT_FOUND", message: "Gone", request_id: "req-12345678" } });
    const error = await apiGet("/missing").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 404, code: "NOT_FOUND", message: "Gone", requestId: "req-12345678" });
  });

  it("keeps validation details", async () => {
    mockFetch(422, {
      error: {
        code: "VALIDATION_ERROR",
        message: "Invalid",
        request_id: "r-12345678",
        details: [{ field: "email", location: "body", message: "required" }],
      },
    });
    await expect(apiGet("/x")).rejects.toMatchObject({ details: [{ field: "email" }] });
  });

  it("accepts listed non-2xx statuses as normal responses", async () => {
    mockFetch(503, { status: "degraded" });
    await expect(apiGet("/health/ready", { acceptStatuses: [503] })).resolves.toEqual({ status: "degraded" });
  });

  it("falls back to the response header request ID for non-envelope errors", async () => {
    mockFetch(502, undefined, { "X-Request-ID": "edge-12345678" });
    await expect(apiGet("/x")).rejects.toMatchObject({ status: 502, code: "HTTP_ERROR", requestId: "edge-12345678" });
  });

  it("reports network failures clearly", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(apiGet("/health")).rejects.toMatchObject({
      status: 0,
      code: "NETWORK_ERROR",
      message: "Cannot reach the KnowFlow AI server.",
    });
  });
});

describe("CSRF protection", () => {
  function clearCookies() {
    for (const name of ["kf_csrf", "__Host-kf_csrf"]) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  }
  afterEach(clearCookies);

  const json = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

  it("sends the token from the CSRF cookie on state-changing requests only", async () => {
    document.cookie = "kf_csrf=abc.def; path=/";
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(json(200, { ok: true })));
    vi.stubGlobal("fetch", fetchMock);

    await apiPost("/workspaces", { name: "Docs" });
    await apiGet("/workspaces");

    const [, postInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(postInit.headers).toMatchObject({ "X-CSRF-Token": "abc.def", "Content-Type": "application/json" });
    expect(postInit.body).toBe(JSON.stringify({ name: "Docs" }));
    const [, getInit] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(getInit.headers).not.toHaveProperty("X-CSRF-Token");
  });

  it("fetches a token first when there is no CSRF cookie", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/auth/csrf") {
        document.cookie = "kf_csrf=fresh.token; path=/";
        return Promise.resolve(json(200, { csrf_token: "fresh.token" }));
      }
      return Promise.resolve(json(200, { ok: true }));
    });
    vi.stubGlobal("fetch", fetchMock);

    await apiPost("/auth/login", { email: "a@b.co", password: "x" });

    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/auth/csrf");
    const [url, init] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(url).toBe("/api/auth/login");
    expect(init.headers).toMatchObject({ "X-CSRF-Token": "fresh.token" });
  });

  it("refreshes the token and retries once after CSRF_FAILED", async () => {
    document.cookie = "kf_csrf=stale.token; path=/";
    let posts = 0;
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url === "/api/auth/csrf") {
        document.cookie = "kf_csrf=new.token; path=/";
        return Promise.resolve(json(200, { csrf_token: "new.token" }));
      }
      posts += 1;
      return Promise.resolve(
        posts === 1
          ? json(403, { error: { code: "CSRF_FAILED", message: "Refresh", request_id: "r-12345678" } })
          : new Response(null, { status: 204 }),
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiDelete("/workspaces/w1")).resolves.toBeUndefined();
    const deletes = fetchMock.mock.calls.filter(([url]) => url === "/api/workspaces/w1") as [string, RequestInit][];
    expect(deletes).toHaveLength(2);
    expect(deletes[1]?.[1].headers).toMatchObject({ "X-CSRF-Token": "new.token" });
  });

  it("does not retry other 403 errors", async () => {
    document.cookie = "kf_csrf=t.t; path=/";
    const fetchMock = vi
      .fn()
      .mockImplementation(() =>
        Promise.resolve(json(403, { error: { code: "FORBIDDEN", message: "No", request_id: "r-12345678" } })),
      );
    vi.stubGlobal("fetch", fetchMock);
    await expect(apiPatch("/workspaces/w1", { name: "x" })).rejects.toMatchObject({ code: "FORBIDDEN" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("exposes field-level validation messages", () => {
    const error = new ApiError(422, "VALIDATION_ERROR", "Invalid", null, [
      { field: "email", location: "body", message: "Enter a valid email" },
    ]);
    expect(error.fieldError("email")).toBe("Enter a valid email");
    expect(error.fieldError("password")).toBeUndefined();
  });
});
