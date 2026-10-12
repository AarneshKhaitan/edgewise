import { useEffect, useState } from "react";
import { fetchHealth, fetchReady, type Health, type Ready } from "../api/health";
import type { VenueState } from "../api/types";
import { useFeedHealth } from "../api/queries";
import { EmptyState, ErrorState, LoadingState } from "../components/ErrorState";
import { formatPercent, formatTime } from "../lib/format";
import { HealthView } from "../HealthView";

const STATE_LABEL: Record<VenueState, string> = {
  up: "Up",
  degraded: "Degraded",
  down: "Down",
  unknown: "No data", // never "down" and never a stale "up": there is nothing to say (BR-05)
};

/** UC10: per-venue feed health. A venue with no data is unknown; unavailable is never shown as zero. */
export function FeedHealthView() {
  const health = useFeedHealth();
  return (
    <section>
      <h1>Feed health</h1>
      {health.isPending && <LoadingState what="feed health" />}
      {health.isError && <ErrorState error={health.error} />}
      {health.isSuccess && health.data.venues.length === 0 && (
        <EmptyState title="No venues are configured yet" />
      )}
      {health.isSuccess && health.data.venues.length > 0 && (
        <table aria-label="Venue health">
          <thead>
            <tr>
              <th scope="col">Venue</th>
              <th scope="col">State</th>
              <th scope="col">Last success</th>
              <th scope="col">Rejection rate</th>
              <th scope="col">Recent events</th>
            </tr>
          </thead>
          <tbody>
            {health.data.venues.map((v) => (
              <tr key={v.venue} data-testid="venue" data-state={v.state}>
                <th scope="row">{v.venue}</th>
                <td>{STATE_LABEL[v.state]}</td>
                <td>{formatTime(v.last_success_at)}</td>
                <td>{formatPercent(v.rejection_rate)}</td>
                <td>
                  {v.recent_events.length === 0
                    ? "None recorded"
                    : v.recent_events.map((e) => `${e.event} (${formatTime(e.at)})`).join("; ")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="muted" data-testid="rejection-rate-meaning">
        Rejection rate is market-level: the share of markets excluded at derivation among the markets
        parsed from responses received in the health policy's rolling window. It is not a per-quote
        rate, and it is shown as unavailable when no market was parsed, never as 0%.
      </p>
      <ApiStatus />
    </section>
  );
}

/** The API's own liveness and readiness: unauthenticated, shown even when the data routes are not. */
function ApiStatus() {
  const [status, setStatus] = useState<{ health: Health; ready: Ready } | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    Promise.all([fetchHealth(), fetchReady()])
      .then(([health, ready]) => live && setStatus({ health, ready }))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, []);

  return (
    <section aria-label="API status">
      <h2>API status</h2>
      {failed && <p role="alert">The API status could not be read.</p>}
      {status && <HealthView health={status.health} ready={status.ready} />}
    </section>
  );
}
