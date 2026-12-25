import { defineConfig, devices } from "@playwright/test";

import { stackEnv } from "./e2e/global-setup";

/**
 * End-to-end tests run the real stack: FastAPI (uvicorn) and the worker (started in global-setup)
 * on a dedicated, freshly migrated database with the deterministic mock AI provider, and the production build of the web app served by `vite preview` with the
 * production security headers.
 */
const API_PORT = 8100;
const WEB_PORT = 4173;

// Use an installed Chrome when the Playwright browser download is not available.
const launchOptions = process.env.PW_CHROMIUM_PATH
  ? { executablePath: process.env.PW_CHROMIUM_PATH, args: ["--no-sandbox"] }
  : {};

export default defineConfig({
  testDir: "./e2e",
  // Only for refreshing the README images: SCREENSHOT_DIR=../../docs/screenshots npx playwright test screenshots
  testIgnore: process.env.SCREENSHOT_DIR ? [] : ["**/screenshots.spec.ts"],
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: "retain-on-failure",
    launchOptions,
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], launchOptions } },
    { name: "mobile", use: { ...devices["Pixel 7"], launchOptions } },
  ],
  webServer: [
    {
      command: `uv run --project ../.. uvicorn knowflow_api.main:create_app --factory --port ${API_PORT}`,
      url: `http://localhost:${API_PORT}/api/health`,
      cwd: "../api",
      reuseExistingServer: false,
      timeout: 60_000,
      env: stackEnv(`http://localhost:${WEB_PORT}`),
    },
    {
      command: "npx vite build && npx vite preview",
      url: `http://localhost:${WEB_PORT}`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: { VITE_API_PROXY: `http://localhost:${API_PORT}` },
    },
  ],
});
