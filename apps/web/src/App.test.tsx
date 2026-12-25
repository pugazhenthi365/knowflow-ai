import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { bodyOf, json, renderWithQuery, stubApi } from "@/test/render";

import { App } from "./App";

const user = { id: "u1", email: "ada@example.com", display_name: "Ada", email_verified: true };
const signedIn = () => json(200, { user, workspaces: [{ id: "w1", name: "Acme", slug: "acme", role: "owner" }], csrf_token: "t" });
const invitations = () => json(200, { email_verified: true, invitations: [] });

afterEach(() => vi.unstubAllGlobals());

describe("App", () => {
  it("shows the landing page to visitors and sends deep links to sign in", async () => {
    window.history.replaceState(null, "", "/");
    stubApi({ "GET /api/auth/session": () => json(401, { error: { code: "UNAUTHENTICATED", message: "x", request_id: "r" } }) });
    const { unmount } = renderWithQuery(<App />);
    expect(await screen.findByText("How it works")).toBeInTheDocument();
    unmount();
    window.history.replaceState(null, "", "/w/w1/documents/d1?passage=p1");
    renderWithQuery(<App />);
    await waitFor(() => expect(window.location.pathname).toBe("/login"));
    expect(new URLSearchParams(window.location.search).get("next")).toBe("/w/w1/documents/d1?passage=p1");
  });

  it("opens the demo workspace", async () => {
    window.history.replaceState(null, "", "/workspaces/new");
    const fetchMock = stubApi({
      "GET /api/auth/session": signedIn,
      "GET /api/invitations": invitations,
      "POST /api/demo/workspace": () => json(429, { error: { code: "RATE_LIMITED", message: "Too many requests.", request_id: "r" } }),
    });
    renderWithQuery(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Open the demo workspace" }));
    expect(await screen.findByText("Too many requests.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalled();
  });

  it("changes the password and explains a wrong current one", async () => {
    window.history.replaceState(null, "", "/account");
    let wrong = true;
    const fetchMock = stubApi({
      "GET /api/auth/session": signedIn,
      "GET /api/invitations": invitations,
      "POST /api/auth/password": () =>
        wrong
          ? json(400, { error: { code: "WRONG_PASSWORD", message: "The current password is not correct.", request_id: "r" } })
          : json(204, null),
    });
    renderWithQuery(<App />);
    fireEvent.change(await screen.findByLabelText("Current password"), { target: { value: "old password" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "a brand new passphrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(screen.getByText("The passwords do not match.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Confirm new password"), { target: { value: "a brand new passphrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("The current password is not correct.")).toBeInTheDocument();
    expect(bodyOf(fetchMock, "POST /api/auth/password")).toEqual({
      current_password: "old password",
      new_password: "a brand new passphrase",
    });
    wrong = false;
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText(/Password changed/)).toBeInTheDocument();
  });

  it("shows not found for unknown pages", async () => {
    window.history.replaceState(null, "", "/w/w1/nope");
    stubApi({
      "GET /api/auth/session": signedIn,
      "GET /api/invitations": invitations,
      "GET /api/workspaces/w1": () => json(404, { error: { code: "WORKSPACE_NOT_FOUND", message: "x", request_id: "r" } }),
    });
    renderWithQuery(<App />);
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });
});
