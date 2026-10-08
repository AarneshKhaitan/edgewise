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
  // happy-dom, not jsdom: jsdom took 30-90 s to initialise on a Windows dev machine,
  // straddling vitest's 60 s worker timeout, so the suite failed intermittently with
  // "Timeout waiting for worker to respond". It also wanted a narrower Node range
  // than the team runs. A component render needs neither.
  test: { environment: "happy-dom", globals: true, setupFiles: ["./src/setupTests.ts"] },
});
