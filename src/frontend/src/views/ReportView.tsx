import { Link, useParams } from "react-router-dom";
import type { DiscrepancyDetail } from "../api/types";
import { useDiscrepancy } from "../api/queries";
import { ErrorState, LoadingState } from "../components/ErrorState";
import { JobBadge, jobKind } from "../components/JobBadge";
import { formatPercent, formatPoints, formatTime } from "../lib/format";
import { safeHref } from "../lib/links";

/** UC2: the report. Every explanation state renders as itself, immediately, never as an empty page. */
export function ReportView() {
  const { id = "" } = useParams();
  const report = useDiscrepancy(id);

  return (
    <section>
      <p>
        <Link to="/">← Feed</Link>
      </p>
      {report.isPending && <LoadingState what="the report" />}
      {report.isError && <ErrorState error={report.error} />}
      {report.isSuccess && <Report d={report.data} />}
    </section>
  );
}

function Report({ d }: { d: DiscrepancyDetail }) {
  return (
    <article>
      <h1>{d.event}</h1>
      <p>{d.outcome}</p>

      <h2>Compared prices</h2>
      <table aria-label="Compared prices">
        <thead>
          <tr>
            <th scope="col">Venue</th>
            <th scope="col">Implied probability</th>
            <th scope="col">Observed</th>
          </tr>
        </thead>
        <tbody>
          {d.venues.map((v) => (
            <tr key={v.venue}>
              <th scope="row">{v.venue}</th>
              <td>{(v.price * 100).toFixed(1)}%</td>
              <td>{formatTime(v.observed_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>Divergence: {formatPoints(d.divergence)}</p>

      <h2>Explanation</h2>
      <JobBadge state={d.explanation_state} classification={d.classification} />
      <ExplanationBody d={d} />
    </article>
  );
}

function ExplanationBody({ d }: { d: DiscrepancyDetail }) {
  const kind = jobKind(d.explanation_state, d.classification);
  switch (kind) {
    case "queued":
      return <p>The explanation is waiting to start. This page updates when it is ready.</p>;
    case "running":
      return <p>The explanation is being produced. This page updates when it is ready.</p>;
    case "deferred":
      return (
        <p>
          The explanation was deferred because a resource limit was reached. This is an operational
          pause, not a finding about this discrepancy.
        </p>
      );
    case "failed":
      return <p>The explanation could not be produced. The discrepancy itself is unaffected.</p>;
    case "unresolved":
      return (
        <p>
          The analysis completed and the available evidence could not support a cause. That is a
          result, not a fault.
        </p>
      );
    case "supported":
      return d.attribution ? <AttributionSection a={d.attribution} /> : null;
  }
}

function AttributionSection({ a }: { a: NonNullable<DiscrepancyDetail["attribution"]> }) {
  return (
    <div>
      <p>
        Attributed to <strong>{a.category}</strong> with confidence {formatPercent(a.confidence, 0)}.
      </p>
      <p>{a.rationale}</p>
      <p>
        <strong>Limitations:</strong> {a.limitations}
      </p>

      <h3>Candidate causes considered</h3>
      <ul aria-label="Candidate causes">
        {a.candidates.map((c) => (
          <li key={c.category} data-selected={c.selected}>
            <strong>{c.category}</strong>
            {c.selected ? " (selected)" : ""}: {c.rationale}
          </li>
        ))}
      </ul>

      <h3>Evidence</h3>
      <ul aria-label="Evidence">
        {a.evidence.map((e) => (
          <li key={e.id}>
            {e.summary}{" "}
            {safeHref(e.source_url) ? (
              <a href={e.source_url} target="_blank" rel="noopener noreferrer">
                source
              </a>
            ) : (
              <span className="muted" title={e.source_url}>
                source unavailable
              </span>
            )}
            <span className="muted">
              {" "}
              published {formatTime(e.published_at)}, first observed {formatTime(e.first_observed_at)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
