import { useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import type { DiscrepancySummary, ExplanationState } from "../api/types";
import { useFeed, type FeedFilters } from "../api/queries";
import { EmptyState, ErrorState, LoadingState, StaleNotice } from "../components/ErrorState";
import { EpisodeBadge, OriginTag } from "../components/EpisodeBadge";
import { ProbabilityRuler } from "../components/ProbabilityRuler";
import { PageHeader } from "../components/Provenance";
import { ExperimentalLabel, EXPLANATION_COPY, ExplanationChip, ThresholdRef } from "../components/ScreeningBadge";
import {
  formatAge,
  formatClock,
  formatPercent,
  formatPoints,
  formatTime,
  localInputToUtc,
  utcToLocalInput,
} from "../lib/format";

/** Group qualifying observations into their episodes, keeping the feed order of first appearance. */
export function byEpisode(items: DiscrepancySummary[]): DiscrepancySummary[][] {
  const groups = new Map<string, DiscrepancySummary[]>();
  for (const item of items) {
    const group = groups.get(item.episode_id) ?? [];
    group.push(item);
    groups.set(item.episode_id, group);
  }
  return [...groups.values()];
}

/** How many loaded observations sit in each explanation state, in lifecycle order. */
export function tallyStates(items: DiscrepancySummary[]): [ExplanationState, number][] {
  const order: ExplanationState[] = ["not_requested", "queued", "running", "done", "failed", "deferred"];
  return order
    .map((s): [ExplanationState, number] => [s, items.filter((i) => i.explanation_state === s).length])
    .filter(([, n]) => n > 0);
}

const FILTER_KEYS = ["event", "market", "from", "to"] as const;

/** UC1: the live feed, listed by EPISODE (Wave 3 §8.2): one card per divergence interval, its
 * qualifying observations inside. Live only: replay data never reaches this view (BR-08). */
export function FeedView() {
  const [params, setParams] = useSearchParams();
  const client = useQueryClient();
  const filters: FeedFilters = {
    event: params.get("event") ?? undefined,
    market: params.get("market") ?? undefined,
    from: params.get("from") ?? undefined,
    to: params.get("to") ?? undefined,
  };
  const filtered = FILTER_KEYS.some((k) => filters[k]);
  const feed = useFeed(filters);

  function applyFilters(form: FormData) {
    const next = new URLSearchParams();
    for (const key of ["event", "market"]) {
      const value = String(form.get(key) ?? "").trim();
      if (value) next.set(key, value);
    }
    for (const key of ["from", "to"]) {
      const value = localInputToUtc(String(form.get(key) ?? ""));
      if (value) next.set(key, value);
    }
    setParams(next);
  }

  // From the newest again: a stale or rejected cursor is never retried as-is (Record 2.1).
  const restart = () => void client.resetQueries({ queryKey: ["feed"] });
  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];
  const groups = byEpisode(items);

  return (
    <section className="view view-feed">
      <PageHeader
        title="Discrepancy feed"
        intro="Cross-venue price gaps flagged by experimental screening, grouped by episode. Backtest replays never appear here; demo sessions are labelled Demo."
        updatedAt={feed.dataUpdatedAt}
        refreshing={feed.isFetching}
      />

      <form
        className="filters"
        aria-label="Filter the feed"
        onSubmit={(e) => {
          e.preventDefault();
          applyFilters(new FormData(e.currentTarget));
        }}
        key={params.toString()} // re-seed the inputs when the URL changes (back, clear)
      >
        <div className="field field-wide">
          <label>
            Event <input name="event" defaultValue={filters.event ?? ""} aria-describedby="event-hint" />
          </label>
          <span id="event-hint" className="field-hint">
            Exact name, any case
          </span>
        </div>
        <div className="field">
          <label>
            Market <input name="market" defaultValue={filters.market ?? ""} />
          </label>
        </div>
        <div className="field">
          <label>
            From (UTC) <input type="datetime-local" name="from" defaultValue={utcToLocalInput(filters.from ?? null)} />
          </label>
        </div>
        <div className="field">
          <label>
            To (UTC) <input type="datetime-local" name="to" defaultValue={utcToLocalInput(filters.to ?? null)} />
          </label>
        </div>
        <div className="filter-actions">
          <button type="submit" className="button">
            Apply filters
          </button>
          {filtered && (
            <button type="button" className="button button-quiet" onClick={() => setParams(new URLSearchParams())}>
              Clear filters
            </button>
          )}
        </div>
      </form>

      {feed.isPending && <LoadingState what="the feed" />}
      {feed.isError && !feed.data && <ErrorState error={feed.error} onRetry={restart} />}
      {feed.isRefetchError && feed.data && (
        <StaleNotice error={feed.error} updatedAt={formatClock(feed.dataUpdatedAt)} onRetry={restart} />
      )}

      {feed.isSuccess && items.length === 0 && !filtered && (
        <EmptyState title="No live discrepancies right now">
          Collection runs in scheduled sessions, so an empty feed is normal between them. It does not
          mean the venues agree.
        </EmptyState>
      )}
      {feed.isSuccess && items.length === 0 && filtered && (
        <EmptyState title="No live discrepancies match these filters">
          The event filter needs the exact event name. Clear the filters to see the whole feed.
        </EmptyState>
      )}

      {items.length > 0 && (
        <>
          <div className="feed-summary">
            <p>
              {items.length} observation{items.length === 1 ? "" : "s"} in {groups.length} episode
              {groups.length === 1 ? "" : "s"} loaded{feed.hasNextPage ? ", more available" : ""}.
            </p>
            <ul className="tally" aria-label="Explanation states on screen">
              {tallyStates(groups.map((g) => g[0])).map(([state, n]) => (
                <li key={state} title={EXPLANATION_COPY[state]}>
                  <span className={`tally-swatch tone-${state}`} aria-hidden="true" />
                  {n} {state.replace("_", " ")}
                </li>
              ))}
            </ul>
          </div>

          <ul className="feed" aria-label="Episodes">
            {groups.map((group) => (
              <EpisodeGroup key={group[0].episode_id} group={group} />
            ))}
          </ul>
        </>
      )}

      {feed.isFetchNextPageError && <ErrorState error={feed.error} onRetry={restart} />}
      {feed.hasNextPage && !feed.isFetchNextPageError && (
        <button
          type="button"
          className="button button-wide"
          onClick={() => feed.fetchNextPage()}
          disabled={feed.isFetchingNextPage}
        >
          {feed.isFetchingNextPage ? "Loading more…" : "Load more"}
        </button>
      )}
    </section>
  );
}

function EpisodeGroup({ group }: { group: DiscrepancySummary[] }) {
  const head = group[0];
  return (
    <li className="episode-card" data-testid="episode-card" data-state={head.episode_state}>
      <header className="episode-head">
        <div>
          <h2>{head.event}</h2>
          <p className="episode-outcome">{head.outcome}</p>
        </div>
        <span className="episode-tags">
          <OriginTag origin={head.origin} />
          <span className={`episode-pill is-${head.episode_state}`}>
            {head.episode_state === "open" ? "Episode open" : "Episode closed"}
          </span>
        </span>
      </header>
      <p className="muted episode-count">
        Episode {head.episode_id}: {group.length} qualifying observation
        {group.length === 1 ? "" : "s"} on this page
      </p>
      <ul className="observations" aria-label={`Observations in episode ${head.episode_id}`}>
        <Observation d={head} />
      </ul>
      {group.length > 1 && <EarlierObservations rows={group.slice(1)} />}
    </li>
  );
}

/** The episode's earlier qualifying observations, compact: one explanation covers the episode, so
 * repeating its chip, threshold and badge on every row only adds noise. Newest first. */
function EarlierObservations({ rows }: { rows: DiscrepancySummary[] }) {
  const venues = Array.from(new Set(rows.flatMap((d) => d.venues.map((v) => v.venue)))).sort();
  return (
    <details className="earlier" data-testid="earlier-observations">
      <summary>
        {rows.length} earlier observation{rows.length === 1 ? "" : "s"} in this episode
      </summary>
      <div className="table-scroll">
        <table className="data-table earlier-table" aria-label="Earlier observations">
          <thead>
            <tr>
              <th scope="col">Observation</th>
              <th scope="col">Market observed</th>
              <th scope="col" className="num">Gap</th>
              {venues.map((v) => (
                <th scope="col" className="num" key={v}>
                  {v}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((d) => (
              <tr key={d.id} data-testid="earlier-observation">
                <th scope="row">
                  <Link to={`/d/${d.id}`}>{d.id}</Link>
                </th>
                <td>{formatTime(d.observed_at)}</td>
                <td className="num">{formatPoints(d.divergence)}</td>
                {venues.map((v) => (
                  <td className="num" key={v}>
                    {formatPercent(d.venues.find((x) => x.venue === v)?.price ?? null)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function Observation({ d }: { d: DiscrepancySummary }) {
  return (
    <li className="observation" data-testid="discrepancy" data-explanation={d.explanation_state}>
      <div className="observation-head">
        <h3>
          <Link to={`/d/${d.id}`}>{d.id}</Link>
        </h3>
        <span className="observation-gap">{formatPoints(d.divergence)}</span>
        <span className="muted">observed {formatTime(d.observed_at)}</span>
      </div>

      <div className="observation-body">
        <ProbabilityRuler venues={d.venues} divergence={d.divergence} />
        <table className="prices-compact" aria-label={`Prices for ${d.id}`}>
          <tbody>
            {d.venues.map((v) => (
              <tr key={v.venue}>
                <th scope="row">{v.venue}</th>
                <td className="num">{formatPercent(v.price)}</td>
                <td className="muted">updated {formatAge(v.freshness_seconds)} before observation</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="observation-foot">
        <ExplanationChip state={d.explanation_state} />
        <ExperimentalLabel label={d.screening_label} />
        <span className="muted">
          <ThresholdRef value={d.threshold_ref} />
        </span>
      </div>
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
    </li>
  );
}
