import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useCurrentUser } from "./auth/AuthGate";

// Until Wave 3 every discrepancy comes from published fixtures, not live venues (BR-08: demo and
// cached data are labelled on screen). Switch off with VITE_DEMO_DATA=false when real data lands.
export const DEMO_DATA = (import.meta.env.VITE_DEMO_DATA as string | undefined) !== "false";

// Feed health is fixture-backed unless the API runs the Postgres health reader (Wave 3 §4.8);
// while it is, its route keeps the label even when the feed and sessions are live.
export const FEED_HEALTH_IS_FIXTURE =
  (import.meta.env.VITE_FEED_HEALTH_SOURCE as string | undefined) !== "postgres";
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

export function Layout() {
  const me = useCurrentUser();
  const { pathname } = useLocation();
  return (
    <div className="app">
      {showsDemoBanner(pathname) && (
        <p className="demo-banner" role="note" data-testid="demo-banner">
          Demonstration data: shown from published fixtures, not from live venues.
        </p>
      )}
      <header>
        <strong>EDGEWISE</strong>
        <nav aria-label="Main">
          <NavLink to="/" end>
            Feed
          </NavLink>
          <NavLink to={FEED_HEALTH_ROUTE}>Feed health</NavLink>
          <NavLink to="/sessions">Sessions</NavLink>
        </nav>
        <span data-testid="current-user">
          {me.display_name}
          {me.privileged ? " (administrator)" : ""}
        </span>
      </header>
      <main>
        <Outlet />
      </main>
      <footer className="muted">Research and analytics only.</footer>
    </div>
  );
}
