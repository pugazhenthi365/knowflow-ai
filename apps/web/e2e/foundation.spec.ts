import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("foundation", () => {
  test("the app loads and reports every platform service as operational", async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    await page.addInitScript(() => {
      (window as unknown as { __cspViolations: string[] }).__cspViolations = [];
      document.addEventListener("securitypolicyviolation", (e) => {
        (window as unknown as { __cspViolations: string[] }).__cspViolations.push(e.violatedDirective);
      });
    });

    await page.goto("/status");
    await expect(page.getByRole("heading", { level: 1, name: "KnowFlow AI status" })).toBeVisible();
    await expect(page.getByTestId("overall-status")).toHaveText("All systems operational");
    for (const check of ["database", "pgvector", "migrations"]) {
      await expect(page.getByTestId(`check-${check}`).getByText("Operational")).toBeVisible();
    }
    await expect(page.getByTestId("check-pgvector")).toContainText(/version \d+\.\d+/);
    await expect(page.getByTestId("check-migrations")).toContainText("at 0005");
    await expect(page.getByText(/API version 1\.0\.0/)).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(await page.evaluate(() => (window as unknown as { __cspViolations: string[] }).__cspViolations)).toEqual([]);
  });

  test("the web app is served with security headers", async ({ request }) => {
    const res = await request.get("/");
    const headers = res.headers();
    expect(headers["content-security-policy"]).toContain("default-src 'self'");
    expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
    expect(headers["x-content-type-options"]).toBe("nosniff");
    expect(headers["x-frame-options"]).toBe("DENY");
  });

  test("API errors reach the browser origin as the standard envelope with a request ID", async ({ request }) => {
    const res = await request.get("/api/does-not-exist", { headers: { "X-Request-ID": "e2e-request-0001" } });
    expect(res.status()).toBe(404);
    expect(res.headers()["x-request-id"]).toBe("e2e-request-0001");
    expect(res.headers()["content-security-policy"]).toBe("default-src 'none'; frame-ancestors 'none'");
    expect(await res.json()).toEqual({
      error: { code: "NOT_FOUND", message: "The requested resource was not found.", request_id: "e2e-request-0001" },
    });
  });

  test("the status page has no accessibility violations", async ({ page }) => {
    await page.goto("/status");
    await expect(page.getByTestId("overall-status")).toBeVisible();
    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });

  test("the layout fits the viewport without horizontal scrolling", async ({ page }) => {
    await page.goto("/status");
    await expect(page.getByTestId("overall-status")).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
});
