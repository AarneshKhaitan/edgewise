import { type FormEvent, useEffect, useRef, useState } from "react";
import { BackArrow, BackLabel } from "../components/BackArrow";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { CAPTURE_OPEN, useCaptureRequests, useRequestCapture, useSession, useSessions } from "../api/queries";
import type { CaptureRequest, Origin, SessionCounts, SessionState, SessionSummary } from "../api/types";
import { useCurrentUser } from "../auth/AuthGate";
import { DemoNote, OriginTag } from "../components/EpisodeBadge";
import { EmptyState, ErrorState, LoadingState } from "../components/ErrorState";
import { PageHeader, Provenance } from "../components/Provenance";
import { UNAVAILABLE, formatCount, formatTime } from "../lib/format";
import { Button } from "../components/ui/button";
import { Table } from "../components/ui/table";

const STATE_LABEL: Record<SessionSummary["state"], string> = {
  planned: "Planned",
  active: "Active",
  closing: "Closing",
  draining: "Draining",
  sealed: "Sealed",
  failed: "Failed",
};

// --- capture sessions requested from the dashboard (revision 2.14 row 5) ---------------------------

const MINUTES = [1, 2, 3, 4, 5];
/** A request normally starts within a poll or two; longer means no capture worker is running. */
const STALE_REQUEST_SECONDS = 30;

const SOURCES: { origin: Origin; label: string; detail: string }[] = [
  {
    origin: "live",
    label: "Live",
    detail:
      "Calls Polymarket's and Kalshi's public APIs. Runs only on a capture worker the operator started with live capture enabled, and needs a network that reaches both venues.",
  },
  {
    origin: "demo",
    label: "Demo",
    detail:
      "Simulates order books for demo markets in politics and world events, with no network call. Everything it produces is labelled Demo.",
  },
];

const REQUEST_LABEL: Record<CaptureRequest["state"], string> = {
  requested: "Waiting for the capture worker",
  running: "Capturing and screening",
  done: "Done",
  failed: "Failed",
};

/** An administrator requests one bounded session; the capture worker runs it (never the browser). */
function StartSession({ open }: { open: boolean }) {
  const request = useRequestCapture();
  const [origin, setOrigin] = useState<Origin>("live");
  const [minutes, setMinutes] = useState(2);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    request.mutate({ origin, minutes });
  };
  return (
    <form className="panel start-session" aria-label="Start a capture session" onSubmit={submit}>
      <h2>Start a capture session</h2>
      <p className="muted">
        One bounded session. Live captures the 28 Oct 2026 FOMC decision (Hike, Hold and Cut) on Polymarket and
        Kalshi; Demo simulates the demo markets. When it ends, its captures are derived and screened against the
        approved threshold, and each new episode is queued for an explanation automatically.
      </p>
      <fieldset>
        <legend>Source</legend>
        {SOURCES.map((s) => (
          <label key={s.origin} className="choice">
            <input
              type="radio"
              name="origin"
              value={s.origin}
              checked={origin === s.origin}
              onChange={() => setOrigin(s.origin)}
            />
            <span>
              <strong>{s.label}</strong> — {s.detail}
            </span>
          </label>
        ))}
      </fieldset>
      <div className="form-row">
        <label>
          Length
          <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
            {MINUTES.map((m) => (
              <option key={m} value={m}>
                {m} {m === 1 ? "minute" : "minutes"}
              </option>
            ))}
          </select>
        </label>
        <Button type="submit" disabled={open || request.isPending}>
          {request.isPending ? "Requesting…" : "Start session"}
        </Button>
      </div>
      {open && <p className="muted">A session is already requested or running; wait for it to finish.</p>}
      {request.isError && <ErrorState error={request.error} />}
    </form>
  );
}

function CaptureQueue({ items, fetchedAt }: { items: CaptureRequest[]; fetchedAt: number }) {
  if (items.length === 0) return null;
  return (
    <section aria-label="Capture requests">
      <h2>Recent capture requests</h2>
      <ul className="capture-queue">
        {items.map((r) => (
          <li key={r.id} data-testid="capture-request" data-state={r.state}>
            <span className={`capture-state is-${r.state}`}>{REQUEST_LABEL[r.state]}</span>
            <span className="name-with-tag">
              {r.origin === "live" ? "Live" : <OriginTag origin="demo" />} · {r.minutes} min
            </span>
            {r.session_id && <Link to={`/sessions/${r.session_id}`}>Session #{r.session_id}</Link>}
            {r.state === "done" && <Link to="/">See its episodes in the feed</Link>}
            <span className="muted">requested {formatTime(r.requested_at)}</span>
            {r.failure_reason && <span>{r.failure_reason}</span>}
            {r.state === "requested" && (fetchedAt - Date.parse(r.requested_at)) / 1000 > STALE_REQUEST_SECONDS && (
              <span className="muted" data-testid="no-capture-worker">
                No capture worker has picked this up yet. The operator runs it in its own window.
              </span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Collection sessions: the windows during which data is captured. The system does not run continuously. */
export function SessionsView() {
  const me = useCurrentUser();
  const requests = useCaptureRequests();
  const queue = requests.data?.items ?? [];
  const open = queue.some((r) => CAPTURE_OPEN.has(r.state));
  const sessions = useSessions(open);
  const items = sessions.data?.pages.flatMap((p) => p.items) ?? [];
  useRefreshWhenCaptureEnds(open);

  return (
    <section className="view view-sessions">
      <PageHeader
        title="Collection sessions"
        intro="Data is captured only inside planned sessions. A sealed session's inputs are frozen; a failed one is never used for evaluation."
        updatedAt={sessions.dataUpdatedAt}
        refreshing={sessions.isFetching}
        polls={false}
      />
      {me.privileged && <StartSession open={open} />}
      <CaptureQueue items={queue} fetchedAt={requests.dataUpdatedAt} />
      {sessions.isPending && <LoadingState what="sessions" />}
      {sessions.isError && <ErrorState error={sessions.error} onRetry={() => void sessions.refetch()} />}
      {sessions.isSuccess && items.length === 0 && (
        <EmptyState title="No sessions have been planned yet">
          Sessions are planned by the ingest worker. Until one runs, there is nothing to capture.
        </EmptyState>
      )}
      {items.length > 0 && (
        <div className="table-scroll">
          <Table aria-label="Sessions" className="data-table sessions-table">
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
                    <span className="name-with-tag">
                      <Link to={`/sessions/${s.id}`}>#{s.id}</Link>
                      <OriginTag origin={s.origin} />
                    </span>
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
          </Table>
        </div>
      )}
      {sessions.hasNextPage && (
        <Button
          type="button" variant="outline" size="wide"
          onClick={() => sessions.fetchNextPage()}
          disabled={sessions.isFetchingNextPage}
        >
          {sessions.isFetchingNextPage ? "Loading more…" : "Load more"}
        </Button>
      )}
    </section>
  );
}

/** When the open request finishes, its session and episodes are new: fetch them once more. */
function useRefreshWhenCaptureEnds(open: boolean) {
  const client = useQueryClient();
  const wasOpen = useRef(open);
  useEffect(() => {
    if (wasOpen.current && !open) {
      void client.invalidateQueries({ queryKey: ["sessions"] });
      void client.invalidateQueries({ queryKey: ["feed"] });
    }
    wasOpen.current = open;
  }, [open, client]);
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
        <Link to="/sessions">
          <BackArrow />
          <BackLabel />
          Sessions
        </Link>
      </p>
      {detail.isPending && <LoadingState what="the session" />}
      {detail.isError && <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />}
      {detail.isSuccess && (
        <article>
          <PageHeader title={`Session #${detail.data.session.id}`} updatedAt={detail.dataUpdatedAt} polls={false} />
          {detail.data.session.origin === "demo" && <DemoNote what="This session's venue bodies" />}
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
