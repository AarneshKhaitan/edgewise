import { Link, useParams } from "react-router-dom";
import { useSession, useSessions } from "../api/queries";
import type { SessionCounts, SessionSummary } from "../api/types";
import { EmptyState, ErrorState, LoadingState } from "../components/ErrorState";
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
    <section>
      <h1>Collection sessions</h1>
      {sessions.isPending && <LoadingState what="sessions" />}
      {sessions.isError && <ErrorState error={sessions.error} />}
      {sessions.isSuccess && items.length === 0 && (
        <EmptyState title="No sessions have been planned yet" />
      )}
      {items.length > 0 && (
        <table aria-label="Sessions">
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
                <td>{STATE_LABEL[s.state]}</td>
                <td>
                  {formatTime(s.planned_start)} → {formatTime(s.planned_end)}
                </td>
                <td>{outcome(s)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {sessions.hasNextPage && (
        <button type="button" onClick={() => sessions.fetchNextPage()} disabled={sessions.isFetchingNextPage}>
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

export function SessionView() {
  const { id = "" } = useParams();
  const detail = useSession(id);
  return (
    <section>
      <p>
        <Link to="/sessions">← Sessions</Link>
      </p>
      {detail.isPending && <LoadingState what="the session" />}
      {detail.isError && <ErrorState error={detail.error} />}
      {detail.isSuccess && (
        <article>
          <h1>Session #{detail.data.session.id}</h1>
          <p>
            {STATE_LABEL[detail.data.session.state]} · {outcome(detail.data.session)}
          </p>
          <dl>
            <dt>Planned</dt>
            <dd>
              {formatTime(detail.data.session.planned_start)} → {formatTime(detail.data.session.planned_end)}
            </dd>
            <dt>Opened</dt>
            <dd>{formatTime(detail.data.session.opened_at)}</dd>
            <dt>Closed</dt>
            <dd>{formatTime(detail.data.session.closed_at)}</dd>
            <dt>Sealed</dt>
            <dd>{formatTime(detail.data.session.sealed_at)}</dd>
          </dl>
          <Counts counts={detail.data.counts} />
        </article>
      )}
    </section>
  );
}

function Counts({ counts }: { counts: SessionCounts }) {
  return (
    <>
      <h2>Capture counts</h2>
      <dl aria-label="Capture counts">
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
        <dd data-testid="no-result-at-seal">
          {counts.no_result_at_seal === null ? `${UNAVAILABLE} until sealed` : formatCount(counts.no_result_at_seal)}
        </dd>
      </dl>
      <p className="muted">
        A request with no result is reported separately from a provider failure.
      </p>
    </>
  );
}
