import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import feedEmpty from "@fixtures/discrepancies.empty.json";
import { ME, fail, mockApi, mockNetworkDown, ok, renderAt } from "../test/harness";

// D-6: 401 and 403 are states; GET /api/me has three outcomes and none is an error.
describe("the auth boundary", () => {
  it("shows the app for a provisioned analyst, without the administrator marker", async () => {
    mockApi({ "/api/discrepancies": ok(feedEmpty) });
    renderAt("/");
    expect(await screen.findByTestId("current-user")).toHaveTextContent("Synthetic Analyst");
    expect(screen.getByTestId("current-user")).not.toHaveTextContent("administrator");
  });

  it("marks a privileged analyst as such, from what the server said", async () => {
    mockApi({ "/api/me": ok(ME.privileged), "/api/discrepancies": ok(feedEmpty) });
    renderAt("/");
    expect(await screen.findByTestId("current-user")).toHaveTextContent("(administrator)");
  });

  it("renders pending as its own view, not as an error, and fetches no data", async () => {
    const { calls } = mockApi({ "/api/me": ok(ME.pending) });
    renderAt("/");
    const pending = await screen.findByTestId("pending");
    expect(pending).toHaveTextContent("awaiting access");
    expect(pending).toHaveTextContent("nothing to retry");
    expect(screen.queryByRole("alert")).toBeNull(); // pending is not an error
    expect(calls.map((c) => c.pathname)).toEqual(["/api/me"]); // protected data is never requested
  });

  it("renders 401 as a sign-in state", async () => {
    mockApi({ "/api/me": fail(401) });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Sign in required");
  });

  it("renders 403 without saying whether anything exists", async () => {
    mockApi({ "/api/me": fail(403) });
    renderAt("/");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("You do not have access");
    expect(alert).not.toHaveTextContent(/exist|found|missing/i);
  });

  it("explains an API that has no verifier configured (501) rather than looking broken", async () => {
    mockApi({ "/api/me": fail(501) });
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not available yet");
  });

  it("says the API cannot be reached when the network is down", async () => {
    mockNetworkDown();
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the API");
  });

  it("sends no Authorization header when no token exists (development mode)", async () => {
    const seen: (string | null)[] = [];
    mockApi({
      "/api/me": (url) => {
        seen.push(url.search);
        return ok(ME.analyst);
      },
      "/api/discrepancies": ok(feedEmpty),
    });
    renderAt("/");
    await screen.findByTestId("current-user");
    expect(seen).toEqual([""]);
  });

  it("attaches a bearer token when one is present", async () => {
    window.localStorage.setItem("edgewise.token", "abc");
    const headers: Record<string, string>[] = [];
    mockApi({ "/api/discrepancies": ok(feedEmpty) });
    const stub = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      headers.push((init?.headers ?? {}) as Record<string, string>);
      return stub(input, init);
    }) as typeof fetch;
    try {
      renderAt("/");
      await screen.findByTestId("current-user");
      expect(headers[0].Authorization).toBe("Bearer abc");
    } finally {
      window.localStorage.removeItem("edgewise.token");
    }
  });
});
