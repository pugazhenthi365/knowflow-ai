import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

export function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return { client, ...render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>) };
}

export const json = (status: number, body: unknown) =>
  new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

type Route = (init: RequestInit) => Response;

/** Stub fetch with a table of "METHOD /api/path" → response factory; unmatched calls fail the test. */
export function stubApi(routes: Record<string, Route>) {
  document.cookie = "kf_csrf=test.token; path=/";
  const fetchMock = vi.fn().mockImplementation((url: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${url}`;
    const route = routes[key];
    if (!route) return Promise.reject(new Error(`Unexpected request: ${key}`));
    return Promise.resolve(route(init));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

export function bodyOf(fetchMock: ReturnType<typeof vi.fn>, key: string): unknown {
  const call = fetchMock.mock.calls.find(([url, init]) => `${(init as RequestInit).method ?? "GET"} ${url as string}` === key);
  return call ? JSON.parse(((call[1] as RequestInit).body as string) ?? "null") : undefined;
}
