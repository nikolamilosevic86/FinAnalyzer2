import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    // Playwright specs live in e2e/ and run via `npx playwright test`.
    exclude: ["e2e/**", "node_modules/**"],
    coverage: {
      provider: "v8",
      reporter: ["text", "html"],
      include: ["src/**"],
      exclude: ["src/test/**", "src/main.tsx", "src/vite-env.d.ts"],
      thresholds: {
        lines: 70,
        statements: 70,
      },
    },
  },
});
