/** Shown wherever a value is not known. Never "0", never blank, never "-": those read as a figure. */
export const UNAVAILABLE = "Unavailable";

export function formatTime(iso: string | null): string {
  if (!iso) return UNAVAILABLE;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return UNAVAILABLE;
  return `${d.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}

/** Time of day only, for "updated at" stamps. */
export function formatClock(epochMs: number): string {
  if (!epochMs) return UNAVAILABLE;
  return `${new Date(epochMs).toISOString().slice(11, 19)} UTC`;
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

/** Seconds as a short age, e.g. 14 -> "14 s", 125 -> "2 min 5 s". */
export function formatAge(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return s ? `${m} min ${s} s` : `${m} min`;
}

/** A metadata version that is null until a later wave records it. Not "none", not blank. */
export function formatVersion(value: string | number | null): string {
  return value === null ? "Not recorded yet" : String(value);
}

/** `<input type="datetime-local">` value, read as UTC, to the RFC 3339 the API expects. */
export function localInputToUtc(value: string): string | undefined {
  if (!value) return undefined;
  const iso = `${value.length === 16 ? `${value}:00` : value}Z`;
  return Number.isNaN(Date.parse(iso)) ? undefined : iso;
}

/** The reverse, for showing a filter that came from the URL. */
export function utcToLocalInput(value: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString().slice(0, 16);
}
