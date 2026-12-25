import { randomInt, randomUUID } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { type APIRequestContext, type Browser, type BrowserContext, expect, type Page, type TestInfo } from "@playwright/test";

import { OUTBOX_DIR } from "./global-setup";

export const WEB_ORIGIN = "http://localhost:4173";
export const PASSWORD = "correct horse battery staple";

export const uniqueEmail = (label: string) => `${label}-${randomUUID().slice(0, 8)}@example.com`;

/**
 * Wait for the most recent emailed link for `path` (e.g. "/verify-email") sent to `to`.
 * The worker delivers emails as JSON files to the E2E outbox directory.
 */
export async function emailedLink(to: string, path: string): Promise<string> {
  const pattern = new RegExp(`(https?://[^\\s]+${path}\\?token=[A-Za-z0-9_-]+)`);
  for (let attempt = 0; attempt < 100; attempt += 1) {
    const links = readdirSync(OUTBOX_DIR)
      .filter((name) => name.endsWith(".json"))
      .map((name) => join(OUTBOX_DIR, name))
      .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs)
      .map((file) => readFileSync(file, "utf8"))
      .filter((content) => content.includes(to))
      .map((content) => pattern.exec((JSON.parse(content) as { text: string }).text)?.[1])
      .filter((link) => link !== undefined);
    if (links[0]) return links[0];
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`No ${path} email sent to ${to}`);
}

/** Give a browser context its own client IP (the API trusts one proxy hop in E2E). */
export async function newClient(browser: Browser, testInfo: TestInfo): Promise<{ context: BrowserContext; page: Page }> {
  const { viewport, userAgent, deviceScaleFactor, isMobile, hasTouch } = testInfo.project.use;
  const context = await browser.newContext({
    baseURL: WEB_ORIGIN,
    viewport: viewport ?? null,
    ...(userAgent ? { userAgent } : {}),
    ...(deviceScaleFactor ? { deviceScaleFactor } : {}),
    isMobile: Boolean(isMobile),
    hasTouch: Boolean(hasTouch),
    extraHTTPHeaders: { "X-Forwarded-For": `10.${randomInt(255)}.${randomInt(255)}.${randomInt(1, 255)}` },
  });
  return { context, page: await context.newPage() };
}

async function csrfHeaders(request: APIRequestContext): Promise<Record<string, string>> {
  const res = await request.get("/api/auth/csrf");
  const { csrf_token } = (await res.json()) as { csrf_token: string };
  return { "X-CSRF-Token": csrf_token, Origin: WEB_ORIGIN };
}

/** State-changing API call from a context, the way the web app makes it (CSRF header + Origin). */
export async function apiPost(request: APIRequestContext, path: string, data?: unknown) {
  return request.post(path, { data, headers: await csrfHeaders(request) });
}

/** Create a verified account through the real API flow and sign the context in. */
export async function signUpVerified(context: BrowserContext, name: string): Promise<string> {
  const email = uniqueEmail(name.toLowerCase());
  const request = context.request;
  expect((await apiPost(request, "/api/auth/register", { display_name: name, email, password: PASSWORD })).status()).toBe(202);
  const token = new URL(await emailedLink(email, "/verify-email")).searchParams.get("token");
  expect((await apiPost(request, "/api/auth/verify-email", { token })).status()).toBe(200);
  expect((await apiPost(request, "/api/auth/login", { email, password: PASSWORD })).status()).toBe(200);
  return email;
}

export async function createWorkspace(context: BrowserContext, name: string): Promise<string> {
  const res = await apiPost(context.request, "/api/workspaces", { name });
  expect(res.status()).toBe(201);
  return ((await res.json()) as { id: string }).id;
}

export async function signInViaUi(page: Page, email: string, password = PASSWORD): Promise<void> {
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

export async function openAccountMenu(page: Page): Promise<void> {
  await page.getByTestId("account-menu").click();
}

/** Upload a file through the API, the way the web app does it, and wait until it is indexed. */
export async function addDocument(
  context: BrowserContext,
  workspaceId: string,
  collectionId: string,
  name: string,
  content: string,
): Promise<string> {
  const base = `/api/workspaces/${workspaceId}`;
  const res = await context.request.post(`${base}/collections/${collectionId}/documents`, {
    multipart: { file: { name, mimeType: "text/plain", buffer: Buffer.from(content) } },
    headers: await csrfHeaders(context.request),
  });
  expect(res.status()).toBe(202);
  const { id } = (await res.json()) as { id: string };
  await expect
    .poll(async () => ((await (await context.request.get(`${base}/documents/${id}`)).json()) as { status: string }).status)
    .toBe("indexed");
  return id;
}

export async function createCollection(context: BrowserContext, workspaceId: string, name: string): Promise<string> {
  const res = await apiPost(context.request, `/api/workspaces/${workspaceId}/collections`, { name });
  expect(res.status()).toBe(201);
  return ((await res.json()) as { id: string }).id;
}

/** Invite someone by email and accept as them. */
export async function addMember(owner: BrowserContext, member: BrowserContext, email: string, workspaceId: string): Promise<void> {
  const invited = await apiPost(owner.request, `/api/workspaces/${workspaceId}/invitations`, { email, role: "member" });
  expect(invited.status()).toBe(201);
  const { id } = (await invited.json()) as { id: string };
  expect((await apiPost(member.request, `/api/invitations/${id}/accept`)).ok()).toBe(true);
}

const AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

/** No WCAG A/AA violations and no sideways scrolling. */
export async function expectAccessible(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze();
  expect(results.violations.map((v) => `${page.url()} ${v.id}: ${v.nodes.map((n) => n.html).join(" | ")}`)).toEqual([]);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, `${page.url()} scrolls sideways`).toBeLessThanOrEqual(0);
}
