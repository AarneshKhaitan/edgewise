/**
 * Where the data on screen comes from, so the UI can say so (BR-08: demo and cached data are
 * labelled on screen). Every flag defaults to the honest, more-labelled answer.
 */

/** `npm run dev:fixtures`: the dev server answers the API from docs/api/fixtures. */
export const FIXTURE_API = import.meta.env.MODE === "fixtures";

// Until Wave 3 every discrepancy comes from published fixtures, not live venues. Switch off with
// VITE_DEMO_DATA=false when the API runs the Postgres readers. The fixture API forces it on.
export const DEMO_DATA =
  FIXTURE_API || (import.meta.env.VITE_DEMO_DATA as string | undefined) !== "false";

// Feed health is fixture-backed unless the API runs the Postgres health reader (Wave 3 §4.8);
// while it is, its route keeps the label even when the feed and sessions are live.
export const FEED_HEALTH_IS_FIXTURE =
  FIXTURE_API || (import.meta.env.VITE_FEED_HEALTH_SOURCE as string | undefined) !== "postgres";

export const FEED_HEALTH_ROUTE = "/feed-health";
const FIXTURE_HEALTH_ROUTES = [FEED_HEALTH_ROUTE];

export function showsDemoBanner(
  pathname: string,
  demoData: boolean = DEMO_DATA,
  healthIsFixture: boolean = FEED_HEALTH_IS_FIXTURE,
): boolean {
  return (
    demoData || (healthIsFixture && FIXTURE_HEALTH_ROUTES.some((route) => pathname.startsWith(route)))
  );
}

/** How often live views refresh. Shown to the user, so it is one number in one place. */
export const POLL_SECONDS = 15;
/** A report whose explanation is queued or running refreshes faster, so the result appears. */
export const IN_FLIGHT_POLL_SECONDS = 5;
