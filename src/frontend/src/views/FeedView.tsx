import { Link, useSearchParams } from "react-router-dom";
import type { DiscrepancySummary } from "../api/types";
import { useFeed } from "../api/queries";
import { EmptyState, ErrorState, LoadingState } from "../components/ErrorState";
import { EpisodeBadge } from "../components/EpisodeBadge";
import { ScreeningBadge } from "../components/ScreeningBadge";
import { formatPoints, formatTime } from "../lib/format";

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

/** UC1: the live feed, listed by EPISODE (Wave 3 §8.2): one card per divergence interval, its
 * qualifying observations inside. Live only: replay data never reaches this view (BR-08). */
export function FeedView() {
  const [params, setParams] = useSearchParams();
  const filters = { event: params.get("event") ?? undefined, market: params.get("market") ?? undefined };
  const feed = useFeed(filters);

  function applyFilters(form: FormData) {
    const next = new URLSearchParams();
    for (const key of ["event", "market"]) {
      const value = String(form.get(key) ?? "").trim();
      if (value) next.set(key, value);
    }
    setParams(next);
  }

  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <section>
      <h1>Discrepancy feed</h1>
      <form
        aria-label="Filter the feed"
        onSubmit={(e) => {
          e.preventDefault();
          applyFilters(new FormData(e.currentTarget));
        }}
      >
        <label>
          Event <input name="event" defaultValue={filters.event ?? ""} />
        </label>
        <label>
          Market <input name="market" defaultValue={filters.market ?? ""} />
        </label>
        <button type="submit">Apply filters</button>
      </form>

      {feed.isPending && <LoadingState what="the feed" />}
      {feed.isError && <ErrorState error={feed.error} />}
      {feed.isSuccess && items.length === 0 && (
        <EmptyState title="No live discrepancies right now">
          Collection runs in scheduled sessions, so an empty feed is normal between them. It does not
          mean the venues agree.
        </EmptyState>
      )}
      {items.length > 0 && (
        <ul className="feed" aria-label="Episodes">
          {byEpisode(items).map((group) => (
            <li key={group[0].episode_id} className="episode-card" data-testid="episode-card">
              <h2>
                {group[0].event} · {group[0].outcome}
              </h2>
              <p className="muted">
                Episode {group[0].episode_id}: {group.length} qualifying observation
                {group.length === 1 ? "" : "s"} on this page
              </p>
              <ul aria-label={`Observations in episode ${group[0].episode_id}`}>
                {group.map((d) => (
                  <li key={d.id} className="card" data-testid="discrepancy">
                    <h2>
                      <Link to={`/d/${d.id}`}>{d.event}</Link>
                    </h2>
                    <p>{d.outcome}</p>
                    <table aria-label={`Prices for ${d.id}`}>
                      <tbody>
                        {d.venues.map((v) => (
                          <tr key={v.venue}>
                            <th scope="row">{v.venue}</th>
                            <td>{(v.price * 100).toFixed(1)}%</td>
                            <td className="muted">updated {v.freshness_seconds}s before observation</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <p>
                      Divergence {formatPoints(d.divergence)} · observed {formatTime(d.observed_at)}
                    </p>
                    <EpisodeBadge
                      episodeId={d.episode_id}
                      state={d.episode_state}
                      closeReason={d.episode_close_reason}
                      openedAt={d.episode_opened_at}
                      revision={d.episode_revision}
                      revisionCount={d.revision_count}
                      mode={d.mode}
                    />
                    <ScreeningBadge
                      label={d.screening_label}
                      thresholdRef={d.threshold_ref}
                      explanationState={d.explanation_state}
                    />
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
      {feed.hasNextPage && (
        <button type="button" onClick={() => feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
          {feed.isFetchingNextPage ? "Loading more…" : "Load more"}
        </button>
      )}
    </section>
  );
}
