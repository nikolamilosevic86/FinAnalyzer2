/**
 * Playwright smoke suite (P6.8, design §4.8).
 *
 * Three browser-level tests against the running stack (vite dev server
 * + API, or the podman-compose frontend). Browser checks catch
 * CSS-visibility and wiring bugs that component tests structurally
 * miss. Run: npx playwright test
 */
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  retries: 0,
  use: {
    baseURL: process.env.SMOKE_BASE_URL ?? "http://localhost:5173",
    ...devices["Desktop Chrome"],
  },
  // Start the vite dev server unless pointed at the compose stack.
  webServer: process.env.SMOKE_BASE_URL
    ? undefined
    : {
        command: "npm run dev",
        url: "http://localhost:5173",
        reuseExistingServer: true,
        timeout: 60_000,
      },
});
