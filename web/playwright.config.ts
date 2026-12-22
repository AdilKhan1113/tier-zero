import { defineConfig } from "@playwright/test";

const url = process.env.TIERZERO_URL ?? "http://localhost:8000";

/** Runs against an application that is already up: `docker compose up`, or the commands in the README. */
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  use: { baseURL: url, viewport: { width: 1280, height: 860 }, trace: "retain-on-failure" },
});
