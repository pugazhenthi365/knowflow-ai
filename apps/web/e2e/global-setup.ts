import { execFileSync, spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const E2E_DATABASE_URL =
  process.env.E2E_DATABASE_URL ?? "postgresql://postgres:postgres@localhost:5432/knowflow_e2e";
export const OUTBOX_DIR = fileURLToPath(new URL("../../../.outbox/e2e", import.meta.url));
const STORAGE_DIR = fileURLToPath(new URL("../../../.storage/e2e", import.meta.url));

/** Settings shared by the API and the worker. */
export function stackEnv(webOrigin: string): Record<string, string> {
  return {
    ENVIRONMENT: "test",
    DATABASE_URL: E2E_DATABASE_URL,
    SECRET_KEY: "e2e-only-secret-key-not-for-production-0123456789",
    CORS_ORIGINS: webOrigin,
    WEB_APP_URL: webOrigin,
    LOG_FORMAT: "json",
    LOG_LEVEL: "WARNING",
    // The E2E browser contexts each send their own X-Forwarded-For, like a hosting proxy would.
    TRUSTED_PROXY_HOPS: "1",
    EMAIL_BACKEND: "outbox",
    MAIL_OUTBOX_DIR: OUTBOX_DIR,
    STORAGE_DIR,
    AI_PROVIDER: "mock",
    WORKER_POLL_INTERVAL_SECONDS: "0.2",
  };
}

/** Rebuilds the E2E database from the Alembic migrations, then starts the worker. Returns the teardown. */
export default function globalSetup(): () => void {
  const dbName = new URL(E2E_DATABASE_URL.replace(/^postgresql(\+psycopg)?:/, "http:")).pathname.slice(1);
  if (!dbName.includes("e2e")) {
    throw new Error(`Refusing to reset database "${dbName}": the E2E database name must contain "e2e".`);
  }
  const apiDir = fileURLToPath(new URL("../../api", import.meta.url));
  const env = { ...process.env, ...stackEnv("http://localhost:4173") };
  const python = ["run", "--project", "../..", "python"];
  const reset = [
    "import os, sqlalchemy as sa",
    "e = sa.create_engine(os.environ['DATABASE_URL'].replace('postgresql://', 'postgresql+psycopg://', 1))",
    "with e.begin() as c:",
    "    c.execute(sa.text('DROP SCHEMA IF EXISTS public CASCADE'))",
    "    c.execute(sa.text('CREATE SCHEMA public'))",
  ].join("\n");
  execFileSync("uv", [...python, "-c", reset], { cwd: apiDir, env, stdio: "inherit" });
  execFileSync("uv", ["run", "--project", "../..", "alembic", "upgrade", "head"], { cwd: apiDir, env, stdio: "inherit" });

  mkdirSync(OUTBOX_DIR, { recursive: true });
  const worker = spawn("uv", [...python, "-m", "knowflow_worker"], { cwd: apiDir, env, stdio: "inherit" });
  return () => {
    worker.kill();
  };
}
