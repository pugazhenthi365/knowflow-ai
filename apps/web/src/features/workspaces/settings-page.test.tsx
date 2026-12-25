import type { MemberOut, SessionOut, WorkspaceOut } from "@knowflow/shared";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { bodyOf, json, renderWithQuery, stubApi } from "@/test/render";

import { assignableRoles, canChangeRole, WorkspaceSettingsPage } from "./settings-page";

const me = { id: "u-me", email: "me@example.com", display_name: "Me", email_verified: true };
const session = { user: me, workspaces: [], csrf_token: "t.t" } as unknown as SessionOut;

function workspace(role: WorkspaceOut["role"]): WorkspaceOut {
  return { id: "w1", name: "Acme", slug: "acme", role, member_count: 3, is_demo: false, created_at: "2026-01-01T00:00:00Z" };
}

const members: MemberOut[] = [
  { user_id: "u-me", email: "me@example.com", display_name: "Me", role: "admin", joined_at: "2026-01-01T00:00:00Z" },
  { user_id: "u-owner", email: "owner@example.com", display_name: "Olive", role: "owner", joined_at: "2026-01-01T00:00:00Z" },
  { user_id: "u-mem", email: "mem@example.com", display_name: "Max", role: "member", joined_at: "2026-01-01T00:00:00Z" },
] as MemberOut[];

afterEach(() => vi.unstubAllGlobals());

describe("role rules", () => {
  it("mirror the server's policy", () => {
    expect(canChangeRole("member", "member")).toBe(false);
    expect(canChangeRole("admin", "member")).toBe(true);
    expect(canChangeRole("admin", "owner")).toBe(false);
    expect(canChangeRole("owner", "owner")).toBe(true);
    expect(assignableRoles("admin")).toEqual(["admin", "member"]);
    expect(assignableRoles("owner")).toEqual(["owner", "admin", "member"]);
  });
});

function api(role: WorkspaceOut["role"], extra: Parameters<typeof stubApi>[0] = {}) {
  return stubApi({
    "GET /api/workspaces/w1": () => json(200, workspace(role)),
    "GET /api/workspaces/w1/members": () => json(200, members.map((m) => (m.user_id === "u-me" ? { ...m, role } : m))),
    "GET /api/workspaces/w1/invitations": () => json(200, []),
    "GET /api/auth/session": () => json(200, session),
    ...extra,
  });
}

describe("WorkspaceSettingsPage", () => {
  it("shows read-only roles and no admin tools to a member", async () => {
    api("member");
    renderWithQuery(<WorkspaceSettingsPage workspaceId="w1" session={session} />);
    expect(await screen.findByText("mem@example.com")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /Role for/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
    expect(screen.queryByText("Invitations")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete workspace" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Workspace name")).toBeDisabled();
  });

  it("lets an admin manage members but not the owner", async () => {
    const fetchMock = api("admin", {
      "PATCH /api/workspaces/w1/members/u-mem": () => json(204, null),
    });
    renderWithQuery(<WorkspaceSettingsPage workspaceId="w1" session={session} />);
    const ownerRow = await screen.findByTestId("member-owner@example.com");
    expect(within(ownerRow).queryByRole("combobox")).not.toBeInTheDocument();
    expect(within(screen.getByTestId("member-me@example.com")).queryByRole("combobox")).not.toBeInTheDocument();

    const select = screen.getByRole("combobox", { name: "Role for Max" });
    expect(within(select).queryByRole("option", { name: "Owner" })).not.toBeInTheDocument();
    fireEvent.change(select, { target: { value: "admin" } });
    await waitFor(() => expect(bodyOf(fetchMock, "PATCH /api/workspaces/w1/members/u-mem")).toEqual({ role: "admin" }));

    expect(screen.getByText("Invitations")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete workspace" })).not.toBeInTheDocument();
  });

  it("sends invitations and shows server errors", async () => {
    const fetchMock = api("admin", {
      "POST /api/workspaces/w1/invitations": () =>
        json(409, { error: { code: "ALREADY_MEMBER", message: "That person is already a member.", request_id: "r-12345678" } }),
    });
    renderWithQuery(<WorkspaceSettingsPage workspaceId="w1" session={session} />);
    fireEvent.change(await screen.findByLabelText("Email address"), { target: { value: "mem@example.com" } });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "admin" } });
    fireEvent.click(screen.getByRole("button", { name: "Send invitation" }));
    expect(await screen.findByText("That person is already a member.")).toBeInTheDocument();
    expect(bodyOf(fetchMock, "POST /api/workspaces/w1/invitations")).toEqual({ email: "mem@example.com", role: "admin" });
  });

  it("requires the owner to type the name before deleting", async () => {
    const fetchMock = api("owner", { "DELETE /api/workspaces/w1": () => json(204, null) });
    renderWithQuery(<WorkspaceSettingsPage workspaceId="w1" session={session} />);
    const button = await screen.findByRole("button", { name: "Delete workspace" });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Type the workspace name/), { target: { value: "Acme" } });
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(() => expect(window.location.pathname).toBe("/"));
    expect(fetchMock.mock.calls.some(([url, init]) => url === "/api/workspaces/w1" && (init as RequestInit).method === "DELETE")).toBe(true);
  });

  it("shows not found for a workspace the user cannot access", async () => {
    stubApi({
      "GET /api/workspaces/w1": () =>
        json(404, { error: { code: "WORKSPACE_NOT_FOUND", message: "Workspace not found.", request_id: "r-12345678" } }),
    });
    renderWithQuery(<WorkspaceSettingsPage workspaceId="w1" session={session} />);
    expect(await screen.findByText("Workspace not found")).toBeInTheDocument();
  });
});
