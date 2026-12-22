import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type UserConfig } from "vitest/config";

export default defineConfig({
  // vitest bundles its own vite copy; the plugin types differ only nominally.
  plugins: [react(), tailwindcss()] as unknown as NonNullable<UserConfig["plugins"]>,
  build: {
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      output: {
        manualChunks: {
          heroui: ["@heroui/react", "react-aria-components"],
          charts: ["recharts"],
        },
      },
    },
  },
  server: {
    proxy: {
      "/api": {
        target: "http://localhost:8001",
        changeOrigin: true,
      },
    },
  },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: false,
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
