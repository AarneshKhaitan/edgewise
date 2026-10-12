/** Shown wherever a value is not known. Never "0", never blank, never "-": those read as a figure. */
export const UNAVAILABLE = "Unavailable";

export function formatTime(iso: string | null): string {
  if (!iso) return UNAVAILABLE;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return UNAVAILABLE;
  return `${d.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}

/** A probability as a percentage; null is unavailable, not 0%. */
export function formatPercent(value: number | null, digits = 1): string {
  return value === null ? UNAVAILABLE : `${(value * 100).toFixed(digits)}%`;
}

/** An absolute probability-point gap, e.g. 0.07 -> "7.0 pts". */
export function formatPoints(divergence: number): string {
  return `${(divergence * 100).toFixed(1)} pts`;
}

export function formatCount(value: number | null, whenNull = UNAVAILABLE): string {
  return value === null ? whenNull : String(value);
}
