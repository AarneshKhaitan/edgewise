import type { ProbeFailure, VenueHealth, VenueState } from "../api/types";
import { useApiStatus, useFeedHealth } from "../api/queries";
import { EmptyState, ErrorState, LoadingState, StaleNotice } from "../components/ErrorState";
import { PageHeader, Provenance } from "../components/Provenance";
import { FEED_HEALTH_IS_FIXTURE } from "../lib/dataSource";
import { UNAVAILABLE, formatClock, formatPercent, formatTime } from "../lib/format";
import { HealthView } from "../HealthView";

const STATE_LABEL: Record<VenueState, string> = {
  up: "Up",
  degraded: "Degraded",
  down: "Down",
  unknown: "No data", // never "down" and never a stale "up": there is nothing to say (BR-05)
};

const STATE_ORDER: VenueState[] = ["up", "degraded", "down", "unknown"];

const FAILURE_TEXT: Record<ProbeFailure, string> = {
  timeout: "timed out",
  connect_failure: "could not connect",
  tls_failure: "TLS check failed",
  http_error: "answered with an error",
  transport_failure: "transport failure",
};

/** What a venue row shows (revision 2.14 row 9). In a session, captured-data health; between
 * sessions, the latest reachability probe (Up if its status endpoint answered, Down if not);
 * with neither, No data. A probe never stands in for a session's own state. */
export function shownState(v: VenueHealth): { state: VenueState; detail: string | null } {
  if (v.state !== "unknown") return { state: v.state, detail: "from captured data" };
  const r = v.reachability;
  if (!r) return { state: "unknown", detail: null };
  const age = Math.max(0, Math.round((Date.now() - Date.parse(r.checked_at)) / 1000));
  return r.reachable
    ? { state: "up", detail: `reachable · checked ${age} s ago · not capturing` }
    : { state: "down", detail: `unreachable (${FAILURE_TEXT[r.failure ?? "transport_failure"]}) · checked ${age} s ago` };
}

/** UC10: per-venue feed health. A venue with no data is unknown; unavailable is never shown as zero. */
export function FeedHealthView() {
  const health = useFeedHealth();
  const venues = health.data?.venues ?? [];
  return (
    <section className="view view-health">
      <PageHeader
        title="Feed health"
        intro="Whether each venue is answering. During a session, judged from the data captured; between sessions, from a reachability check of each venue's status endpoint."
        updatedAt={health.dataUpdatedAt}
        refreshing={health.isFetching}
      />
      {FEED_HEALTH_IS_FIXTURE && (
        <p className="source-note" data-testid="health-source">
          <strong>These states come from a published fixture</strong>, not from measuring the venues. The API
          serves feed health from <code>docs/api/fixtures/feeds.health.json</code> until it runs with{" "}
          <code>EDGEWISE_FEED_HEALTH_READER=postgres</code>.
        </p>
      )}

      {health.isPending && <LoadingState what="feed health" />}
      {health.isError && !health.data && <ErrorState error={health.error} onRetry={() => void health.refetch()} />}
      {health.isRefetchError && health.data && (
        <StaleNotice
          error={health.error}
          updatedAt={formatClock(health.dataUpdatedAt)}
          onRetry={() => void health.refetch()}
        />
      )}
      {health.isSuccess && venues.length === 0 && (
        <EmptyState title="No venues are configured yet">
          Venues appear here once a feed configuration names them.
        </EmptyState>
      )}
      {venues.length > 0 && (
        <>
          <ul className="state-strip" aria-label="Venues by state">
            {STATE_ORDER.map((state) => {
              const n = venues.filter((v) => shownState(v).state === state).length;
              return n ? (
                <li key={state} className={`venue-state is-${state}`}>
                  <strong>{n}</strong> {STATE_LABEL[state].toLowerCase()}
                </li>
              ) : null;
            })}
          </ul>
          <div className="table-scroll">
            <table aria-label="Venue health" className="data-table health-table">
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
                {venues.map((v) => (
                  <VenueRow key={v.venue} v={v} />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="muted" data-testid="rejection-rate-meaning">
        Rejection rate is market-level: the share of markets excluded at derivation among the markets
        parsed from responses received in the health policy's rolling window. It is not a per-quote
        rate, and it is shown as unavailable when no market was parsed, never as 0%.
      </p>
      {health.data && <Provenance metadata={health.data.metadata} />}
      <ApiStatus />
    </section>
  );
}

function VenueRow({ v }: { v: VenueHealth }) {
  const shown = shownState(v);
  return (
    <tr data-testid="venue" data-state={shown.state} data-session-state={v.state}>
      <th scope="row">{v.venue}</th>
      <td>
        <span className={`venue-state is-${shown.state}`}>{STATE_LABEL[shown.state]}</span>
        {shown.detail && (
          <span className="muted state-detail" data-testid="state-detail">
            {shown.detail}
          </span>
        )}
      </td>
      <td className={v.last_success_at === null ? "is-unavailable" : undefined}>{formatTime(v.last_success_at)}</td>
      <td className={v.rejection_rate === null ? "is-unavailable num" : "num"}>{formatPercent(v.rejection_rate)}</td>
      <td>
        {v.recent_events.length === 0 ? (
          <span className="muted">None recorded</span>
        ) : (
          <ol className="events">
            {v.recent_events.map((e) => (
              <li key={`${e.at}-${e.event}`}>
                <span>{e.event}</span> <span className="muted">({formatTime(e.at)})</span>
              </li>
            ))}
          </ol>
        )}
      </td>
    </tr>
  );
}

/** The API's own liveness and readiness: unauthenticated, shown even when the data routes are not. */
function ApiStatus() {
  const status = useApiStatus();
  return (
    <section aria-label="API status" className="api-status">
      <h2>API status</h2>
      {status.isPending && <p className="muted">Checking the API…</p>}
      {status.isError && !status.data && (
        <p className="inline-error">The API status could not be read: {UNAVAILABLE.toLowerCase()}.</p>
      )}
      {status.data && <HealthView health={status.data.health} ready={status.data.ready} />}
    </section>
  );
}
