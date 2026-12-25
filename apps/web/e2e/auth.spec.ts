import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { apiPost, emailedLink, newClient, openAccountMenu, PASSWORD, signInViaUi, signUpVerified, uniqueEmail } from "./support";

const AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

test.describe("authentication", () => {
  test("register, verify by email, sign in and create the first workspace", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    const email = uniqueEmail("ada");

    await page.goto("/register");
    await page.getByLabel("Name").fill("Ada Lovelace");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Create account" }).click();

    await expect(page).toHaveURL(/\/login\?notice=registered/);
    await expect(page.getByText("Account created.")).toBeVisible();
    await signInViaUi(page, email);

    // No workspace yet: the app asks for one, and warns that the email is unverified.
    await expect(page.getByRole("heading", { name: "Create your first workspace" })).toBeVisible();
    await expect(page.getByText(/Verify your email address to accept/)).toBeVisible();

    await page.goto((await emailedLink(email, "/verify-email")).replace(/^https?:\/\/[^/]+/, ""));
    await expect(page.getByText("Your email address is verified.")).toBeVisible();
    await page.getByRole("link", { name: "Continue" }).click();
    await expect(page.getByText(/Verify your email address to accept/)).toHaveCount(0);

    await page.getByLabel("Workspace name").fill("Analytical Engines");
    await page.getByRole("button", { name: "Create workspace" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Analytical Engines" })).toBeVisible();
    await expect(page).toHaveURL(/\/w\/[0-9a-f-]{36}$/);
    await context.close();
  });

  test("wrong passwords get one generic message", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    const email = await signUpVerified(context, "Grace");
    await context.clearCookies();

    await page.goto("/login");
    await signInViaUi(page, email, "not the right password");
    await expect(page.getByText("Invalid email or password.")).toBeVisible();
    await signInViaUi(page, uniqueEmail("nobody"), "not the right password");
    await expect(page.getByText("Invalid email or password.")).toBeVisible();
    await context.close();
  });

  test("password reset signs out every session and the new password works", async ({ browser }, testInfo) => {
    const first = await newClient(browser, testInfo);
    const email = await signUpVerified(first.context, "Hedy");
    await first.page.goto("/");
    await expect(first.page.getByRole("heading", { name: "Create your first workspace" })).toBeVisible();

    const second = await newClient(browser, testInfo);
    await second.page.goto("/forgot-password");
    await second.page.getByLabel("Email").fill(email);
    await second.page.getByRole("button", { name: "Send reset link" }).click();
    await expect(second.page.getByText(/If an account exists/)).toBeVisible();

    await second.page.goto((await emailedLink(email, "/reset-password")).replace(/^https?:\/\/[^/]+/, ""));
    await second.page.getByLabel("New password", { exact: true }).fill("a brand new passphrase");
    await second.page.getByLabel("Confirm new password").fill("a brand new passphrase");
    await second.page.getByRole("button", { name: "Change password" }).click();
    await expect(second.page.getByText("Password changed.")).toBeVisible();

    // The first browser's session was revoked by the reset.
    expect((await first.context.request.get("/api/auth/session")).status()).toBe(401);
    await first.page.reload();
    await expect(first.page).toHaveURL(/\/login/);

    await signInViaUi(second.page, email, PASSWORD);
    await expect(second.page.getByText("Invalid email or password.")).toBeVisible();
    await signInViaUi(second.page, email, "a brand new passphrase");
    await expect(second.page.getByRole("heading", { name: "Create your first workspace" })).toBeVisible();
    await first.context.close();
    await second.context.close();
  });

  test("protected pages redirect to sign in and come back afterwards", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    const email = await signUpVerified(context, "Katherine");
    await context.clearCookies();

    await page.goto("/invitations");
    await expect(page).toHaveURL(/\/login\?next=%2Finvitations/);
    await signInViaUi(page, email);
    await expect(page).toHaveURL(/\/invitations$/);
    await expect(page.getByRole("heading", { name: "Invitations" })).toBeVisible();
    await context.close();
  });

  test("sign out ends the session on the server", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    await signUpVerified(context, "Barbara");
    await page.goto("/");
    await openAccountMenu(page);
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page).toHaveURL(/\/login\?notice=signed-out/);
    expect((await context.request.get("/api/auth/session")).status()).toBe(401);
    await context.close();
  });

  test("state-changing requests without a valid CSRF token are rejected", async ({ browser }, testInfo) => {
    const { context } = await newClient(browser, testInfo);
    await signUpVerified(context, "Radia");

    const noToken = await context.request.post("/api/workspaces", { data: { name: "Nope" } });
    expect(noToken.status()).toBe(403);
    expect((await noToken.json()).error.code).toBe("CSRF_FAILED");

    const { csrf_token } = (await (await context.request.get("/api/auth/csrf")).json()) as { csrf_token: string };
    const foreignOrigin = await context.request.post("/api/workspaces", {
      data: { name: "Nope" },
      headers: { "X-CSRF-Token": csrf_token, Origin: "https://evil.example" },
    });
    expect(foreignOrigin.status()).toBe(403);

    const ok = await apiPost(context.request, "/api/workspaces", { name: "Fine" });
    expect(ok.status()).toBe(201);
    await context.close();
  });

  test("auth pages have no accessibility violations and fit the screen", async ({ browser }, testInfo) => {
    const { context, page } = await newClient(browser, testInfo);
    for (const path of ["/login", "/register", "/forgot-password"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const results = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze();
      expect(results.violations.map((v) => `${path} ${v.id}: ${v.help}`)).toEqual([]);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow).toBeLessThanOrEqual(0);
    }
    await context.close();
  });
});
