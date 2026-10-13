import { Link, useParams } from "react-router-dom";
import { useSession, useSessions } from "../api/queries";
import type { SessionCounts, SessionState, SessionSummary } from "../api/types";
import { EmptyState, ErrorState, LoadingState } from "../components/ErrorState";
import { PageHeader, Provenance } from "../components/Provenance";
import { UNAVAILABLE, formatCount, formatTime } from "../lib/format";

const STATE_LABEL: Record<SessionSummary["state"], string> = {
  planned: "Planned",
  active: "Active",
  closing: "Closing",
  draining: "Draining",
  sealed: "Sealed",
  failed: "Failed",
};

/** Collection sessions: the windows during which data is captured. The system does not run continuously. */
export function SessionsView() {
  const sessions = useSessions();
  const items = sessions.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <section className="view view-sessions">
      <PageHeader
        title="Collection sessions"
        intro="Data is captured only inside planned sessions. A sealed session's inputs are frozen; a failed one is never used for evaluation."
        updatedAt={sessions.dataUpdatedAt}
        refreshing={sessions.isFetching}
        polls={false}
      />
      {sessions.isPending && <LoadingState what="sessions" />}
      {sessions.isError && <ErrorState error={sessions.error} onRetry={() => void sessions.refetch()} />}
      {sessions.isSuccess && items.length === 0 && (
        <EmptyState title="No sessions have been planned yet">
          Sessions are planned by the ingest worker. Until one runs, there is nothing to capture.
        </EmptyState>
      )}
      {items.length > 0 && (
        <div className="table-scroll">
          <table aria-label="Sessions" className="data-table sessions-table">
            <thead>
              <tr>
                <th scope="col">Session</th>
                <th scope="col">State</th>
                <th scope="col">Planned window</th>
                <th scope="col">Outcome</th>
              </tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.id} data-testid="session" data-state={s.state}>
                  <th scope="row">
                    <Link to={`/sessions/${s.id}`}>#{s.id}</Link>
                  </th>
                  <td>
                    <span className={`session-state is-${s.state}`}>{STATE_LABEL[s.state]}</span>
                  </td>
                  <td>
                    {formatTime(s.planned_start)} to {formatTime(s.planned_end)}
                  </td>
                  <td>{outcome(s)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {sessions.hasNextPage && (
        <button
          type="button"
          className="button button-wide"
          onClick={() => sessions.fetchNextPage()}
          disabled={sessions.isFetchingNextPage}
        >
          {sessions.isFetchingNextPage ? "Loading more…" : "Load more"}
        </button>
      )}
    </section>
  );
}

function outcome(s: SessionSummary): string {
  if (s.state === "failed") return `Failed: ${s.failure_reason ?? "reason not recorded"}`;
  if (s.state === "sealed") return s.drain_outcome === "incomplete" ? "Sealed, drain incomplete" : "Sealed, drain complete";
  return "Not finished";
}

const LIFECYCLE: SessionState[] = ["planned", "active", "closing", "draining", "sealed"];

/** The one-way lifecycle (Build Plan §02), with where this session is. `failed` leaves the line. */
function Lifecycle({ s }: { s: SessionSummary }) {
  const reached = s.state === "failed" ? lastReachedBeforeFailure(s) : LIFECYCLE.indexOf(s.state);
  return (
    <ol className="lifecycle" aria-label="Session lifecycle">
      {LIFECYCLE.map((step, i) => {
        const status =
          s.state === "failed" ? (i <= reached ? "done" : "skipped") : i < reached ? "done" : i === reached ? "current" : "ahead";
        return (
          <li key={step} className={`step is-${status}`} aria-current={status === "current" ? "step" : undefined}>
            {STATE_LABEL[step]}
          </li>
        );
      })}
      {s.state === "failed" && (
        <li className="step is-failed" aria-current="step">
          Failed
        </li>
      )}
    </ol>
  );
}

/** A failed session records when it opened and closed, which is all that says how far it got. */
function lastReachedBeforeFailure(s: SessionSummary): number {
  if (s.closed_at) return LIFECYCLE.indexOf("closing");
  if (s.opened_at) return LIFECYCLE.indexOf("active");
  return LIFECYCLE.indexOf("planned");
}

export function SessionView() {
  const { id = "" } = useParams();
  const detail = useSession(id);
  return (
    <section className="view view-session">
      <p className="back">
        <Link to="/sessions">← Sessions</Link>
      </p>
      {detail.isPending && <LoadingState what="the session" />}
      {detail.isError && <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />}
      {detail.isSuccess && (
        <article>
          <PageHeader title={`Session #${detail.data.session.id}`} updatedAt={detail.dataUpdatedAt} polls={false} />
          <p className="session-outcome">
            <span className={`session-state is-${detail.data.session.state}`}>
              {STATE_LABEL[detail.data.session.state]}
            </span>{" "}
            {outcome(detail.data.session)}
          </p>
          <Lifecycle s={detail.data.session} />
          <div className="session-grid">
            <section>
              <h2>Timeline</h2>
              <dl className="facts">
                <dt>Planned</dt>
                <dd>
                  {formatTime(detail.data.session.planned_start)} to {formatTime(detail.data.session.planned_end)}
                </dd>
                <dt>Opened</dt>
                <dd className={detail.data.session.opened_at === null ? "is-unavailable" : undefined}>
                  {formatTime(detail.data.session.opened_at)}
                </dd>
                <dt>Closed</dt>
                <dd className={detail.data.session.closed_at === null ? "is-unavailable" : undefined}>
                  {formatTime(detail.data.session.closed_at)}
                </dd>
                <dt>Sealed</dt>
                <dd className={detail.data.session.sealed_at === null ? "is-unavailable" : undefined}>
                  {formatTime(detail.data.session.sealed_at)}
                </dd>
              </dl>
            </section>
            <section>
              <Counts counts={detail.data.counts} />
            </section>
          </div>
          <Provenance metadata={detail.data.metadata} />
        </article>
      )}
    </section>
  );
}

function Counts({ counts }: { counts: SessionCounts }) {
  return (
    <>
      <h2>Capture counts</h2>
      <dl aria-label="Capture counts" className="facts facts-numbers">
        <dt>Requests attempted</dt>
        <dd>{counts.attempts}</dd>
        <dt>Results recorded</dt>
        <dd>{counts.results}</dd>
        <dt>Responses stored</dt>
        <dd>{counts.responses}</dd>
        <dt>Failed results</dt>
        <dd>{counts.failed_results}</dd>
        <dt>No result at seal</dt>
        {/* null means "not known until the session seals", which is not the same as none (0). */}
        <dd data-testid="no-result-at-seal" className={counts.no_result_at_seal === null ? "is-unavailable" : undefined}>
          {counts.no_result_at_seal === null ? `${UNAVAILABLE} until sealed` : formatCount(counts.no_result_at_seal)}
        </dd>
      </dl>
      <p className="muted">
        A request with no result is reported separately from a provider failure.
      </p>
    </>
  );
}
