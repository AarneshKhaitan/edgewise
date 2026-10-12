import { Link, useParams } from "react-router-dom";
import type { DiscrepancyDetail, ExplanationAttribution } from "../api/types";
import { useDiscrepancy } from "../api/queries";
import { ErrorState, LoadingState } from "../components/ErrorState";
import { EpisodeBadge } from "../components/EpisodeBadge";
import { ScreeningBadge } from "../components/ScreeningBadge";
import { formatPoints, formatTime } from "../lib/format";

/** UC2: the report. Screening provenance stays visible; an explanation appears only once committed. */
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

      <h2>Episode</h2>
      <EpisodeBadge
        episodeId={d.episode_id}
        state={d.episode_state}
        closeReason={d.episode_close_reason}
        openedAt={d.episode_opened_at}
        revision={d.episode_revision}
        revisionCount={d.revision_count}
        mode={d.mode}
      />

      <h2>Screening</h2>
      <ScreeningBadge
        label={d.screening_label}
        thresholdRef={d.threshold_ref}
        explanationState={d.explanation_state}
      />
      {d.attribution && <Explanation a={d.attribution} />}
    </article>
  );
}

const CATEGORY: Record<ExplanationAttribution["classification"], string> = {
  information_driven: "Information-driven",
  liquidity_driven: "Liquidity-driven",
  stale_pricing: "Stale pricing",
  unresolved: "Unresolved — the evidence does not support a cause",
};

/** B19: the committed result. The evidence list is the persisted citations, in cited order. */
function Explanation({ a }: { a: ExplanationAttribution }) {
  return (
    <section aria-label="Explanation">
      <h2>Explanation</h2>
      <p data-testid="classification">
        {CATEGORY[a.classification]}
        {a.confidence !== null && ` · confidence ${(a.confidence * 100).toFixed(0)}% (experimental)`}
      </p>
      <p>{a.narrative}</p>
      {a.evidence.length > 0 && (
        <ol aria-label="Evidence">
          {a.evidence.map((e) => (
            <li key={`${e.source_id}:${e.source_ref}`}>
              {e.source_id} · {e.source_ref} · available {formatTime(e.available_at)}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
