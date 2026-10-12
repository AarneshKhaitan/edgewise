import { Link, useSearchParams } from "react-router-dom";
import { useFeed } from "../api/queries";
import { EmptyState, ErrorState, LoadingState } from "../components/ErrorState";
import { EpisodeBadge } from "../components/EpisodeBadge";
import { ScreeningBadge } from "../components/ScreeningBadge";
import { formatPoints, formatTime } from "../lib/format";

/** UC1: the live discrepancy feed. Live only: replay data never reaches this view (BR-08). */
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
        <ul className="feed" aria-label="Discrepancies">
          {items.map((d) => (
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
      )}
      {feed.hasNextPage && (
        <button type="button" onClick={() => feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
          {feed.isFetchingNextPage ? "Loading more…" : "Load more"}
        </button>
      )}
    </section>
  );
}
