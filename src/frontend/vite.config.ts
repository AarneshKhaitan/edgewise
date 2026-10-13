/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { PROXIED } from "./src/api/proxied.ts";

export default defineConfig({
  plugins: [react()],
  resolve: {
    // The published contract's fixtures (docs/api/fixtures) drive the tests.
    alias: { "@fixtures": fileURLToPath(new URL("../../docs/api/fixtures", import.meta.url)) },
  },
  server: {
    port: 5173,
    // Without this the dev server on 5173 and the API on 8000 are different origins, so every
    // request needs CORS -- and EDGEWISE_CORS_ORIGINS is empty in .env.example, so a fresh
    // clone could not call the API at all. Proxying makes it same-origin and removes the
    // failure mode rather than documenting around it.
    proxy: Object.fromEntries(
      PROXIED.map((p) => [p, { target: "http://127.0.0.1:8000", changeOrigin: false }]),
    ),
  },
  // happy-dom, not jsdom: jsdom took 30-90 s to initialise on a Windows dev machine,
  // straddling vitest's 60 s worker timeout, so the suite failed intermittently with
  // "Timeout waiting for worker to respond". It also wanted a narrower Node range
  // than the team runs. A component render needs neither.
  // Two workers, not one per core: each holds its own DOM, and the suite runs after the
  // backend's, when the machine has the least memory left.
  test: {
    environment: "happy-dom",
    globals: true,
    setupFiles: ["./src/setupTests.ts"],
    maxWorkers: 2,
  },
});
