/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

export default defineConfig({
  plugins: [react()],
  resolve: {
    // The published contract's fixtures (docs/api/fixtures) drive the tests.
    alias: { "@fixtures": fileURLToPath(new URL("../../docs/api/fixtures", import.meta.url)) },
  },
  server: { port: 5173 },
  test: { environment: "jsdom", globals: true, setupFiles: ["./src/setupTests.ts"] },
});
