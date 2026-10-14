import { Link, useParams } from "react-router-dom";
import { BackArrow, BackLabel } from "../components/BackArrow";
import type { DiscrepancyDetail, ExplanationAttribution, ExplanationState } from "../api/types";
import { IN_FLIGHT, useDiscrepancy } from "../api/queries";
import { ErrorState, LoadingState, StaleNotice } from "../components/ErrorState";
import { DemoNote, EpisodeBadge } from "../components/EpisodeBadge";
import { NoteMark, Notes } from "../components/Notes";
import { ProbabilityRuler } from "../components/ProbabilityRuler";
import { PageHeader, Provenance } from "../components/Provenance";
import { EXPLANATION_COPY, EXPLANATION_TONE, ScreeningBadge } from "../components/ScreeningBadge";
import { IN_FLIGHT_POLL_SECONDS } from "../lib/dataSource";
import { formatAge, formatClock, formatPercent, formatPoints, formatTime } from "../lib/format";
import { download, exportFilename, reportCsv, reportJson, reportRecord } from "../lib/reportExport";
import { Button } from "../components/ui/button";
import { Table } from "../components/ui/table";

/** UC2: the report. Screening provenance stays visible; an explanation appears only once committed. */
export function ReportView() {
  const { id = "" } = useParams();
  const report = useDiscrepancy(id);

  return (
    <section className="view view-report">
      <p className="back">
        <Link to="/">
          <BackArrow />
          <BackLabel />
          Feed
        </Link>
      </p>
      {report.isPending && <LoadingState what="the report" />}
      {report.isError && !report.data && <ErrorState error={report.error} onRetry={() => void report.refetch()} />}
      {report.isRefetchError && report.data && (
        <StaleNotice
          error={report.error}
          updatedAt={formatClock(report.dataUpdatedAt)}
          onRetry={() => void report.refetch()}
        />
      )}
      {report.data && <Report d={report.data} updatedAt={report.dataUpdatedAt} refreshing={report.isFetching} />}
    </section>
  );
}

/** The release notes for one report, numbered in the order their marks appear. */
function reportNotes(d: DiscrepancyDetail) {
  const notes = [
    <>
      Divergence is the absolute gap in implied probability between the venues, screened against the threshold
      under Screening. The screen is provisional and has not been calibrated; it flags a gap for review.
    </>,
    "Each venue's price with its margin removed (de-vig), so the venues compare on the same scale.",
  ];
  return notes;
}

function Report({ d, updatedAt, refreshing }: { d: DiscrepancyDetail; updatedAt: number; refreshing: boolean }) {
  const polling = IN_FLIGHT.has(d.explanation_state);
  return (
    <article className="report">
      <PageHeader title={d.event} intro={d.outcome} updatedAt={updatedAt} refreshing={refreshing} polls={false} />
      {d.origin === "demo" && <DemoNote />}
      <ExportReport d={d} />

      <div className="report-grid">
        <section className="report-main">
          <div className="gap-figure">
            <p className="gap-value">
              {formatPoints(d.divergence)}
              <NoteMark n={1} scope="report" />
            </p>
            <p className="gap-caption">
              <span>Divergence: {formatPoints(d.divergence)}</span>
              <span className="muted" data-testid="observed">
                absolute gap in implied probability, market observed {formatTime(d.observed_at)}
                {d.detected_at !== d.observed_at && <> · detector decided {formatTime(d.detected_at)}</>}
              </span>
            </p>
          </div>
          <ProbabilityRuler venues={d.venues} divergence={d.divergence} size="large" />

          <h2>Compared prices</h2>
          <div className="table-scroll">
            <Table aria-label="Compared prices" className="data-table">
              <thead>
                <tr>
                  <th scope="col">Venue</th>
                  <th scope="col">
                    Implied probability
                    <NoteMark n={2} scope="report" />
                  </th>
                  <th scope="col">Observed</th>
                  <th scope="col">Age at observation</th>
                </tr>
              </thead>
              <tbody>
                {d.venues.map((v) => (
                  <tr key={v.venue}>
                    <th scope="row">{v.venue}</th>
                    <td className="num">{formatPercent(v.price)}</td>
                    <td>{formatTime(v.observed_at)}</td>
                    <td className="num">{formatAge(v.freshness_seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          <p className="muted table-note">Implied probability after removing the venue margin (de-vig).</p>

          <ExplanationPanel
            state={d.explanation_state}
            attribution={d.attribution}
            polling={polling}
            queuedSince={d.detected_at}
            fetchedAt={updatedAt}
          />
          <Notes scope="report" label="Report notes" notes={reportNotes(d)} />
        </section>

        <aside className="report-side">
          <section className="side-block">
            <h2>Screening</h2>
            <ScreeningBadge
              label={d.screening_label}
              thresholdRef={d.threshold_ref}
              explanationState={d.explanation_state}
              showExplanation={false}
            />
            <p className="muted">
              Flagged by a provisional screen against the threshold above. No calibrated significance is
              claimed for it.
            </p>
          </section>
          <section className="side-block">
            <h2>Episode</h2>
            <EpisodeBadge
              episodeId={d.episode_id}
              state={d.episode_state}
              closeReason={d.episode_close_reason}
              openedAt={d.episode_opened_at}
              revision={d.episode_revision}
              revisionCount={d.revision_count}
              mode={d.mode}
              origin={d.origin}
            />
          </section>
          <section className="side-block">
            <Provenance metadata={d.metadata} />
          </section>
        </aside>
      </div>
    </article>
  );
}

/** What each unfinished or stopped state means. None of them is a finding about the gap. */
const STATE_DETAIL: Record<Exclude<ExplanationState, "done">, string> = {
  not_requested: "No explanation job exists for this episode revision, so there is no attribution to show. The screening result stands on its own.",
  queued: `The job is waiting for a worker. This page checks again every ${IN_FLIGHT_POLL_SECONDS} s and shows the result when it is committed.`,
  running: `The job is being worked on now. This page checks again every ${IN_FLIGHT_POLL_SECONDS} s and shows the result when it is committed.`,
  failed: "The job stopped without committing a result: a provider error, exhausted retries or unsupported citations. This is an operational failure; it says nothing about the cause of the gap.",
  deferred: "The budget guard or a provider limit held the job back. A deferral is not a finding: the cause of the gap is still unknown.",
};

/** Export the report as shown: JSON (complete, nested) or CSV (one row per venue quote). Built in
 * the browser from the data on screen, with its origin and its experimental/simulated flags. */
function ExportReport({ d }: { d: DiscrepancyDetail }) {
  const save = (kind: "json" | "csv") => {
    const record = reportRecord(d);
    if (kind === "json") download(reportJson(record), exportFilename(record, "json"), "application/json");
    else download(reportCsv(record), exportFilename(record, "csv"), "text/csv");
  };
  return (
    <div className="report-export" role="group" aria-label="Export report">
      <span className="muted">Export report</span>
      <Button type="button" variant="outline" size="sm" onClick={() => save("json")}>
        JSON
      </Button>
      <Button type="button" variant="outline" size="sm" onClick={() => save("csv")}>
        CSV
      </Button>
      <span className="muted">
        includes its {d.origin === "demo" ? "Demo" : "Live"} origin and experimental
        {d.origin === "demo" ? " and simulated" : ""} flags
      </span>
    </div>
  );
}

/** A queued job normally starts within a poll or two; longer means no explanation worker runs. */
export const STALE_EXPLANATION_SECONDS = 30;

function ExplanationPanel({
  state,
  attribution,
  polling,
  queuedSince,
  fetchedAt,
}: {
  state: ExplanationState;
  attribution: ExplanationAttribution | null;
  polling: boolean;
  queuedSince: string;
  fetchedAt: number;
}) {
  // The job is queued with its episode revision, never after this discrepancy's detection, so
  // measuring from detected_at can only understate how long it has waited.
  const stale =
    state === "queued" && (fetchedAt - Date.parse(queuedSince)) / 1000 > STALE_EXPLANATION_SECONDS;
  // B19: a result exists exactly when the job is done. Anything else is an operational state.
  if (state === "done" && attribution) return <Explanation a={attribution} />;
  return (
    <div className={`explain-panel tone-${EXPLANATION_TONE[state]}`} data-testid="explanation-state" data-kind={state}>
      <div className="explain-head">
        <h2>Explanation</h2>
        <p className="explain-state">
          {polling && <span className="spinner" aria-hidden="true" />}
          {EXPLANATION_COPY[state]}
        </p>
      </div>
      <p>{state === "done" ? "The job is done but no committed explanation was returned." : STATE_DETAIL[state]}</p>
      {stale && (
        <p className="source-note" data-testid="no-explain-worker">
          Still queued after {STALE_EXPLANATION_SECONDS} seconds: no explanation worker has picked this up yet.
          Explanations are produced by the explanation worker, which the operator runs in its own window; this page
          shows the result as soon as it does.
        </p>
      )}
    </div>
  );
}

const CATEGORY: Record<ExplanationAttribution["classification"], string> = {
  information_driven: "Information-driven",
  liquidity_driven: "Liquidity-driven",
  stale_pricing: "Stale pricing",
  unresolved: "Unresolved — the evidence does not support a cause",
};

// Revision 2.13: MR-D's only evidence source. Its liquidity items are observed facts, not a cause.
export const FIRST_PARTY_SOURCE = "edgewise-first-party-market-data";
export const FIRST_PARTY_NOTE =
  "First-party market data only: quote ages and order-book facts are context, not proof of a cause.";
// Revision 2.14 row 8: demo episodes only. A simulated headline, never real reporting.
export const DEMO_NEWS_SOURCE = "edgewise-demo-simulated-news";
const SOURCE_LABEL: Record<string, string> = {
  [FIRST_PARTY_SOURCE]: "First-party market data",
  [DEMO_NEWS_SOURCE]: "Simulated demo news (not real reporting)",
};

/** B19: the committed result. The evidence list is the persisted citations, in cited order. */
export function Explanation({ a }: { a: ExplanationAttribution }) {
  const unresolved = a.classification === "unresolved";
  return (
    <section aria-label="Explanation" className={`explain-panel tone-result${unresolved ? " is-unresolved" : ""}`}>
      <div className="explain-head">
        <h2>Explanation</h2>
        <p className="explain-state">{EXPLANATION_COPY.done}</p>
      </div>
      <p data-testid="classification" className="classification">
        {CATEGORY[a.classification]}
        {a.confidence !== null && ` · confidence ${(a.confidence * 100).toFixed(0)}% (experimental)`}
      </p>
      {a.confidence !== null && (
        <div className="confidence" aria-hidden="true">
          <span style={{ width: `${a.confidence * 100}%` }} />
        </div>
      )}
      {unresolved && (
        <p className="muted">
          Unresolved is a committed result: the pipeline finished and the bound evidence did not support
          any of the three causes. It is not an error.
        </p>
      )}
      <p className="narrative">{a.narrative}</p>
      {a.evidence.length > 0 && a.evidence.every((e) => e.source_id === FIRST_PARTY_SOURCE) && (
        <p className="muted" data-testid="first-party-note">
          {FIRST_PARTY_NOTE}
        </p>
      )}
      {a.evidence.length > 0 ? (
        <>
          <h3>Cited evidence</h3>
          <ol aria-label="Evidence" className="evidence">
            {a.evidence.map((e) => (
              <li key={`${e.source_id}:${e.source_ref}`} title={e.source_ref}>
                <span className="evidence-title">{e.title ?? e.source_ref}</span>
                <span className="evidence-source">
                  {SOURCE_LABEL[e.source_id] ?? e.source_id}
                </span>{" "}
                · available{" "}
                {formatTime(e.available_at)}
              </li>
            ))}
          </ol>
          <p className="muted">In the order cited. Each item was available before the explanation's cutoff.</p>
        </>
      ) : (
        <p className="muted">No evidence was cited.</p>
      )}
      {a.confidence !== null && (
        <p className="muted">Confidence is the pipeline's own figure. It is experimental and not calibrated.</p>
      )}
    </section>
  );
}
