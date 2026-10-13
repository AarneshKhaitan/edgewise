import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useCurrentUser } from "./auth/AuthGate";
import {
  DEMO_DATA,
  FEED_HEALTH_IS_FIXTURE,
  FEED_HEALTH_ROUTE,
  FIXTURE_API,
  showsDemoBanner,
} from "./lib/dataSource";

// Re-exported: tests and the proxy check import these from here.
export { DEMO_DATA, FEED_HEALTH_IS_FIXTURE, FEED_HEALTH_ROUTE, showsDemoBanner };

function bannerText(pathname: string): string {
  if (FIXTURE_API) return "Demonstration data: shown from published fixtures by the development fixture API, not from live venues.";
  if (DEMO_DATA) return "Demonstration data: shown from published fixtures, not from live venues.";
  if (pathname.startsWith(FEED_HEALTH_ROUTE))
    return "Demonstration data: feed health is still served from published fixtures, not measured from live venues.";
  return "";
}

export function Layout() {
  const me = useCurrentUser();
  const { pathname } = useLocation();
  const banner = showsDemoBanner(pathname);
  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="rail">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">EDGEWISE</span>
        </div>
        <nav aria-label="Main" className="rail-nav">
          <NavLink to="/" end>
            Feed
          </NavLink>
          <NavLink to={FEED_HEALTH_ROUTE}>
            Feed health
            {FEED_HEALTH_IS_FIXTURE && <span className="nav-tag">fixture</span>}
          </NavLink>
          <NavLink to="/sessions">Sessions</NavLink>
          <span className="rail-section" aria-hidden="true">Evaluation</span>
          <NavLink to="/backtests">Backtests</NavLink>
          <NavLink to="/analytics">Analytics</NavLink>
          <NavLink to="/datasets">
            Datasets
            {!me.privileged && <span className="nav-tag">admin</span>}
          </NavLink>
        </nav>
        <div className="rail-note">
          <p>
            <strong>Experimental screening.</strong> Flags are provisional, screened against a fixed
            threshold that has not been calibrated.
          </p>
        </div>
        <div className="rail-user">
          <span className="rail-user-label">Signed in as</span>
          <span data-testid="current-user">
            {me.display_name}
            {me.privileged ? " (administrator)" : ""}
          </span>
        </div>
      </aside>
      <div className="workspace">
        {banner && (
          <p className="demo-banner" role="note" data-testid="demo-banner">
            {bannerText(pathname)}
          </p>
        )}
        <main id="main" tabIndex={-1}>
          <Outlet />
        </main>
        <footer className="muted">
          Research and analytics only. Nothing here is a recommendation to act on a price.
        </footer>
      </div>
    </div>
  );
}
