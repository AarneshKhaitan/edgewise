import type { ReactElement } from "react";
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

/** Navigation glyphs. Decorative only: every link is named by its text, so they are aria-hidden. */
const GLYPHS: Record<string, ReactElement> = {
  // two venue marks on a probability line: the gap the feed is about
  feed: (
    <>
      <path d="M2.5 10h15" />
      <circle cx="7" cy="10" r="2.2" />
      <circle cx="13.5" cy="10" r="2.2" />
    </>
  ),
  health: <path d="M2.5 10.5h3.2l1.9-4.8 3 9 2-4.2h4.9" />,
  sessions: (
    <>
      <circle cx="10" cy="10" r="7" />
      <path d="M10 6.2V10l2.6 1.7" />
    </>
  ),
  backtests: (
    <>
      <path d="M4.4 7.6A6.3 6.3 0 1 1 3.9 12" />
      <path d="M3.6 3.9v3.9h3.9" />
    </>
  ),
  analytics: <path d="M5 15.5V10M10 15.5V5M15 15.5V8.5" />,
  datasets: (
    <>
      <ellipse cx="10" cy="5.2" rx="6" ry="2.3" />
      <path d="M4 5.2v9.6c0 1.3 2.7 2.3 6 2.3s6-1 6-2.3V5.2M4 10c0 1.3 2.7 2.3 6 2.3s6-1 6-2.3" />
    </>
  ),
};

function Glyph({ name }: { name: keyof typeof GLYPHS }) {
  return (
    <svg className="nav-glyph" viewBox="0 0 20 20" aria-hidden="true" focusable="false">
      {GLYPHS[name]}
    </svg>
  );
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
            <Glyph name="feed" />
            <span className="nav-label">Feed</span>
          </NavLink>
          <NavLink to={FEED_HEALTH_ROUTE}>
            <Glyph name="health" />
            <span className="nav-label">Feed health</span>
            {FEED_HEALTH_IS_FIXTURE && <span className="nav-tag">fixture</span>}
          </NavLink>
          <NavLink to="/sessions">
            <Glyph name="sessions" />
            <span className="nav-label">Sessions</span>
          </NavLink>
          <span className="rail-section" aria-hidden="true">Evaluation</span>
          <NavLink to="/backtests">
            <Glyph name="backtests" />
            <span className="nav-label">Backtests</span>
          </NavLink>
          <NavLink to="/analytics">
            <Glyph name="analytics" />
            <span className="nav-label">Analytics</span>
          </NavLink>
          <NavLink to="/datasets">
            <Glyph name="datasets" />
            <span className="nav-label">Datasets</span>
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
