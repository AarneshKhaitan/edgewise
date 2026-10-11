import { PROXIED } from "./proxied";

/** The failure this guards against is silent: the client calls a path the dev server does not
 * proxy, the browser makes a cross-origin request, CORS blocks it, and the view shows an error
 * that looks like a backend fault. Asserting the wiring is cheaper than a browser run. */
describe("every path the client calls is proxied in development", () => {
  const CALLED = ["/api/discrepancies", "/api/feeds/health", "/api/sessions", "/api/me", "/health", "/ready"];

  it("covers each prefix", () => {
    for (const path of CALLED) {
      expect(PROXIED.some((p) => path.startsWith(p))).toBe(true);
    }
  });

  it("proxies nothing broader than needed", () => {
    expect(PROXIED).not.toContain("/");
  });
});

describe("the API status calls are same-origin", () => {
  it("requests /health and /ready relative to the page, so the dev proxy forwards them", async () => {
    const { fetchHealth, fetchReady } = await import("./health");
    const seen: string[] = [];
    const original = globalThis.fetch;
    globalThis.fetch = (async (url: string) => {
      seen.push(String(url));
      return new Response(JSON.stringify({}), { status: 200 });
    }) as typeof fetch;
    try {
      await fetchHealth();
      await fetchReady();
    } finally {
      globalThis.fetch = original;
    }
    expect(seen).toEqual(["/health", "/ready"]);
  });
});

describe("no dashboard route collides with a proxied API path", () => {
  it("keeps SPA routes outside every proxied prefix, so a refresh shows the page", async () => {
    const { FEED_HEALTH_ROUTE } = await import("../Layout");
    for (const route of ["/", "/sessions", "/d/d-1", FEED_HEALTH_ROUTE]) {
      expect(PROXIED.some((p) => route === p || route.startsWith(`${p}/`))).toBe(false);
    }
  });
});
