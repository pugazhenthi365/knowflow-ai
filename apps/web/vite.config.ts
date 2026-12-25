/// <reference types="vitest/config" />
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// One definition of the browser security headers, used by `vite preview` (and the E2E
// tests, which run against the production build) and later by the hosting config.
const securityHeaders = JSON.parse(
  readFileSync(new URL("./security-headers.json", import.meta.url), "utf-8"),
) as Record<string, string>;

// The browser always calls /api on its own origin; locally Vite forwards it to FastAPI.
const apiTarget = process.env.VITE_API_PROXY ?? "http://localhost:8000";
const proxy = { "/api": { target: apiTarget, changeOrigin: false } };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, strictPort: true, proxy },
  preview: { port: 4173, strictPort: true, proxy, headers: securityHeaders },
  // Fonts stay files: the Content-Security-Policy does not allow fonts from data: addresses.
  build: { sourcemap: false, assetsInlineLimit: 0 },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
  },
});
