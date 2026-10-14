import type { CSSProperties } from "react";
import type { VenuePrice } from "../api/types";
import { formatPercent, formatPoints } from "../lib/format";

/** A stable colour slot per venue name, so venue-a is the same colour on every screen. */
export function venueSlot(venue: string): number {
  let h = 0;
  for (const ch of venue) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return h % 4;
}

/**
 * The divergence drawn on the scale it is measured on: implied probability, 0-100%. Each venue is
 * a mark; the band between the lowest and highest is the gap the screen flagged. The table next to
 * it carries the same numbers for anyone not using the picture.
 */
export function ProbabilityRuler({
  venues,
  divergence,
  size = "regular",
}: {
  venues: VenuePrice[];
  divergence: number;
  size?: "regular" | "large";
}) {
  const sorted = [...venues].sort((a, b) => a.price - b.price);
  const low = sorted[0]?.price ?? 0;
  const high = sorted[sorted.length - 1]?.price ?? 0;
  const label = `${sorted.map((v) => `${v.venue} ${formatPercent(v.price)}`).join(", ")}; gap ${formatPoints(divergence)}`;

  return (
    <figure className={`ruler ruler-${size}`} role="img" aria-label={label}>
      <div className="ruler-track">
        <div
          className="ruler-gap"
          data-flip={high > 0.85 ? "" : undefined}
          // Presentational: the lens is tinted from the lowest venue's colour to the highest's.
          data-low={sorted.length ? venueSlot(sorted[0].venue) : undefined}
          data-high={sorted.length ? venueSlot(sorted[sorted.length - 1].venue) : undefined}
          style={{ left: `${low * 100}%`, width: `${Math.max((high - low) * 100, 0.4)}%` } as CSSProperties}
        >
          <span className="ruler-gap-label">{formatPoints(divergence)}</span>
        </div>
        {sorted.map((v, i) => (
          <div
            key={v.venue}
            className={`ruler-mark ${i % 2 === 0 ? "below" : "above"}`}
            data-slot={venueSlot(v.venue)}
            style={{ left: `${v.price * 100}%` } as CSSProperties}
          >
            <span className="ruler-mark-label" data-edge={v.price < 0.12 ? "start" : v.price > 0.88 ? "end" : undefined}>
              <span className="ruler-venue">{v.venue}</span> {formatPercent(v.price)}
            </span>
          </div>
        ))}
      </div>
      <div className="ruler-scale" aria-hidden="true">
        {[0, 25, 50, 75, 100].map((t) => (
          <span key={t} className={t === 25 || t === 75 ? "minor" : undefined} style={{ left: `${t}%` }}>
            {t}%
          </span>
        ))}
      </div>
    </figure>
  );
}
