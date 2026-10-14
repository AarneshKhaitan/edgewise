/// <reference types="vitest/config" />
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";
import { PROXIED } from "./src/api/proxied.ts";
import { createFixtureApi } from "./dev/fixtureApi.ts";

const FIXTURES = fileURLToPath(new URL("../../docs/api/fixtures", import.meta.url));

/** `npm run dev:fixtures` (vite --mode fixtures): answer /api, /health and /ready from the published
 * fixtures inside the dev server, so the dashboard runs with no Python API. The client still makes
 * the same relative requests; only who answers them changes. Never part of a build. */
function fixtureApi(): Plugin {
  return {
    name: "edgewise-fixture-api",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use(createFixtureApi(FIXTURES));
    },
  };
}

export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss(), ...(mode === "fixtures" ? [fixtureApi()] : [])],
  resolve: {
    // The published contract's fixtures (docs/api/fixtures) drive the tests.
    alias: { "@fixtures": FIXTURES },
  },
  server: {
    port: 5173,
    host: "127.0.0.1", // not localhost: on Windows localhost tries IPv6 first and stalls
    // Without this the dev server on 5173 and the API on 8000 are different origins, so every
    // request needs CORS -- and EDGEWISE_CORS_ORIGINS is empty in .env.example, so a fresh
    // clone could not call the API at all. Proxying makes it same-origin and removes the
    // failure mode rather than documenting around it. In fixtures mode the middleware above
    // answers first and the proxy is never reached.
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
    testTimeout: 15000, // above the 5 s findBy wait in setupTests, so a slow wait fails with its message
  },
}));
