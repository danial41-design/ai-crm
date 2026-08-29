import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  // Kept inside the frontend package: Node resolves @playwright/test by walking up
  // from the spec file, so specs outside this package cannot import it.
  testDir: "./tests/e2e",
  fullyParallel: false,
  // The stack under test is the production image, so every route is compiled before
  // the server accepts a request. Browsers now contend only for the backend's own
  // workers; the cap stays modest because registration is deliberately CPU-heavy.
  workers: 2,
  // Every test registers an organisation (argon2 is ~1.5s by design), runs AI
  // onboarding and then loads the board. That chain still outgrows Playwright's 30s
  // default, though it no longer has route compilation in front of it.
  timeout: 60_000,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? [["html", { open: "never" }], ["github"]] : "list",
  use: {
    // Must match an entry in the backend's CORS_ORIGINS exactly: browsers compare
    // origins literally, so 127.0.0.1 and localhost are different origins.
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
