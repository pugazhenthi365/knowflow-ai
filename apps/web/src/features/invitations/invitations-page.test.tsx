import type { MyInvitationsOut } from "@knowflow/shared";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, renderWithQuery, stubApi } from "@/test/render";

import { InvitationsPage } from "./invitations-page";

const pending: MyInvitationsOut = {
  email_verified: true,
  invitations: [
    {
      id: "inv1",
      role: "member",
      expires_at: "2027-01-01T00:00:00Z",
      invited_by: "Olive",
      workspace: { id: "w9", name: "Research" },
    },
  ],
} as unknown as MyInvitationsOut;

afterEach(() => vi.unstubAllGlobals());

describe("InvitationsPage", () => {
  it("asks unverified users to verify first", async () => {
    stubApi({ "GET /api/invitations": () => json(200, { email_verified: false, invitations: [] }) });
    renderWithQuery(<InvitationsPage />);
    expect(await screen.findByText(/Verify your email address/)).toBeInTheDocument();
  });

  it("accepts an invitation and opens the workspace", async () => {
    window.history.replaceState(null, "", "/invitations");
    const fetchMock = stubApi({
      "GET /api/invitations": () => json(200, pending),
      "POST /api/invitations/inv1/accept": () => json(200, { id: "w9", name: "Research", slug: "research", role: "member" }),
      "GET /api/auth/session": () => json(200, { user: {}, workspaces: [], csrf_token: "t" }),
    });
    renderWithQuery(<InvitationsPage />);
    expect(await screen.findByText("Olive invited you", { exact: false })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(window.location.pathname).toBe("/w/w9"));
    expect(fetchMock).toHaveBeenCalledWith("/api/invitations/inv1/accept", expect.objectContaining({ method: "POST" }));
  });

  it("declines an invitation", async () => {
    let declined = false;
    stubApi({
      "GET /api/invitations": () => json(200, declined ? { email_verified: true, invitations: [] } : pending),
      "POST /api/invitations/inv1/reject": () => {
        declined = true;
        return json(204, null);
      },
    });
    renderWithQuery(<InvitationsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Decline" }));
    expect(await screen.findByText("You have no pending invitations.")).toBeInTheDocument();
  });
});
