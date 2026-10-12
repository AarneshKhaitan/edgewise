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
