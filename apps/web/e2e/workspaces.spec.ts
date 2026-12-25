import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { apiPost, createWorkspace, newClient, signUpVerified } from "./support";

test.describe("workspaces", () => {
  test("invite, accept, change role and remove a member", async ({ browser }, testInfo) => {
    const owner = await newClient(browser, testInfo);
    const member = await newClient(browser, testInfo);
    await signUpVerified(owner.context, "Owner");
    const memberEmail = await signUpVerified(member.context, "Member");
    const workspaceId = await createWorkspace(owner.context, "Lab Notes");

    // Owner invites through the settings page.
    await owner.page.goto(`/w/${workspaceId}/settings`);
    await owner.page.getByLabel("Email address").fill(memberEmail);
    await owner.page.getByRole("button", { name: "Send invitation" }).click();
    await expect(owner.page.getByText(`Invitation sent to ${memberEmail}.`)).toBeVisible();
    await expect(owner.page.getByRole("list", { name: "Pending invitations" })).toContainText(memberEmail);

    // Before accepting, the invitee cannot see the workspace.
    await member.page.goto(`/w/${workspaceId}`);
    await expect(member.page.getByRole("heading", { name: "Workspace not found" })).toBeVisible();

    await member.page.goto("/invitations");
    await expect(member.page.getByTestId("invitation-Lab Notes")).toContainText("Owner invited you as member");
    await member.page.getByRole("button", { name: "Accept" }).click();
    await expect(member.page.getByRole("heading", { level: 1, name: "Lab Notes" })).toBeVisible();
    await expect(member.page.getByText("member", { exact: true })).toBeVisible();

    // Owner promotes the new member to admin.
    await owner.page.reload();
    const row = owner.page.getByTestId(`member-${memberEmail}`);
    await row.getByRole("combobox").selectOption("admin");
    await expect(row.getByRole("combobox")).toHaveValue("admin");
    await member.page.goto(`/w/${workspaceId}/settings`);
    await expect(member.page.getByRole("button", { name: "Send invitation" })).toBeVisible();
    // Admins cannot touch the owner.
    await expect(member.page.locator("[data-testid^='member-owner-']").getByRole("combobox")).toHaveCount(0);

    // Owner removes the member; the member immediately loses access on the server.
    await row.getByRole("button", { name: /Remove/ }).click();
    await expect(row).toHaveCount(0);
    expect((await member.context.request.get(`/api/workspaces/${workspaceId}`)).status()).toBe(404);
    await member.page.reload();
    await expect(member.page.getByRole("heading", { name: "Workspace not found" })).toBeVisible();

    await owner.context.close();
    await member.context.close();
  });

  test("declining an invitation does not grant access", async ({ browser }, testInfo) => {
    const owner = await newClient(browser, testInfo);
    const invitee = await newClient(browser, testInfo);
    await signUpVerified(owner.context, "Owner");
    const inviteeEmail = await signUpVerified(invitee.context, "Invitee");
    const workspaceId = await createWorkspace(owner.context, "Private Plans");
    expect((await apiPost(owner.context.request, `/api/workspaces/${workspaceId}/invitations`, { email: inviteeEmail, role: "member" })).status()).toBe(201);

    await invitee.page.goto("/invitations");
    await invitee.page.getByRole("button", { name: "Decline" }).click();
    await expect(invitee.page.getByText("You have no pending invitations.")).toBeVisible();
    expect((await invitee.context.request.get(`/api/workspaces/${workspaceId}`)).status()).toBe(404);
    await owner.context.close();
    await invitee.context.close();
  });

  test("switching workspaces and remembering the last one", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Switcher");
    const first = await createWorkspace(context, "Alpha Team");
    const second = await createWorkspace(context, "Beta Team");

    await page.goto(`/w/${first}`);
    await expect(page.getByRole("heading", { level: 1, name: "Alpha Team" })).toBeVisible();
    await page.getByLabel("Switch workspace").selectOption({ label: "Beta Team" });
    await expect(page).toHaveURL(new RegExp(`/w/${second}$`));
    await expect(page.getByRole("heading", { level: 1, name: "Beta Team" })).toBeVisible();

    await page.goto("/");
    await expect(page).toHaveURL(new RegExp(`/w/${second}$`));
    await context.close();
  });

  test("one user cannot read or change another workspace", async ({ browser }, testInfo) => {
    const alice = await newClient(browser, testInfo);
    const mallory = await newClient(browser, testInfo);
    await signUpVerified(alice.context, "Alice");
    await signUpVerified(mallory.context, "Mallory");
    const target = await createWorkspace(alice.context, "Alice Only");

    await mallory.page.goto(`/w/${target}/settings`);
    await expect(mallory.page.getByRole("heading", { name: "Workspace not found" })).toBeVisible();
    const req = mallory.context.request;
    expect((await req.get(`/api/workspaces/${target}/members`)).status()).toBe(404);
    expect((await apiPost(req, `/api/workspaces/${target}/invitations`, { email: "x@example.com", role: "admin" })).status()).toBe(404);
    const workspaces = (await (await req.get("/api/workspaces")).json()) as { id: string }[];
    expect(workspaces.map((w) => w.id)).not.toContain(target);
    await alice.context.close();
    await mallory.context.close();
  });

  test("the settings page has no accessibility violations", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Axe");
    const id = await createWorkspace(context, "Accessible");
    await page.goto(`/w/${id}/settings`);
    await expect(page.getByRole("list", { name: "Workspace members" })).toBeVisible();
    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    await context.close();
  });
});
