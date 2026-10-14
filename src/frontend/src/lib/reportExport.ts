import type { DiscrepancyDetail } from "../api/types";

/** Evidence sources whose items are simulated, never real reporting (revision 2.14 row 8). */
const SIMULATED_SOURCES = new Set(["edgewise-demo-simulated-news"]);
const DEMO_THRESHOLD = /demo|provisional/i;

export const EXPORT_FORMAT = "edgewise-discrepancy-report-v1";

/** One discrepancy report as a self-describing record. Built from the report the page already
 * shows, so the file says exactly what the screen said: no field is recomputed or inferred. */
export function reportRecord(d: DiscrepancyDetail, exportedAt: Date = new Date()) {
  const a = d.attribution;
  const evidence = (a?.evidence ?? []).map((e) => ({
    title: e.title,
    source_id: e.source_id,
    source_ref: e.source_ref,
    available_at: e.available_at,
    simulated: SIMULATED_SOURCES.has(e.source_id),
  }));
  return {
    format: EXPORT_FORMAT,
    exported_at: exportedAt.toISOString(),
    discrepancy_id: d.id,
    event: d.event,
    outcome: d.outcome,
    divergence: d.divergence,
    observed_at: d.observed_at,
    detected_at: d.detected_at,
    venues: d.venues.map((v) => ({
      venue: v.venue,
      implied_probability: v.price,
      quoted_at: v.observed_at,
      age_at_observation_seconds: v.freshness_seconds,
    })),
    threshold_ref: d.threshold_ref,
    origin: d.origin,
    mode: d.mode,
    episode: {
      id: d.episode_id,
      revision: d.episode_revision,
      state: d.episode_state,
      close_reason: d.episode_close_reason,
      opened_at: d.episode_opened_at,
    },
    explanation: {
      state: d.explanation_state,
      classification: a?.classification ?? null,
      confidence: a?.confidence ?? null,
      narrative: a?.narrative ?? null,
      cited_evidence: evidence,
    },
    flags: {
      screening_label: d.screening_label, // always "experimental": a screen, not a finding
      experimental: true,
      confidence_calibrated: false,
      demo_threshold: DEMO_THRESHOLD.test(d.threshold_ref),
      simulated_market_data: d.origin === "demo",
      simulated_news_cited: evidence.some((e) => e.simulated),
      trading_recommendation: false,
    },
    provenance: { generated_at: d.metadata.generated_at, config_version: d.metadata.config_version },
  };
}

export type ReportRecord = ReturnType<typeof reportRecord>;

export function reportJson(record: ReportRecord): string {
  return JSON.stringify(record, null, 2) + "\n";
}

/** A spreadsheet can execute a cell that starts with = + - @ (CSV injection): quote it as text. */
function cell(value: unknown): string {
  let text = value === null || value === undefined ? "" : String(value);
  if (/^[=+\-@\t\r]/.test(text) && !/^-?\d/.test(text)) text = `'${text}`;
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

const CSV_COLUMNS = [
  "discrepancy_id",
  "event",
  "outcome",
  "origin",
  "venue",
  "implied_probability",
  "quoted_at",
  "age_at_observation_seconds",
  "divergence",
  "observed_at",
  "detected_at",
  "threshold_ref",
  "demo_threshold",
  "screening_label",
  "explanation_state",
  "classification",
  "confidence",
  "cited_evidence",
  "simulated_market_data",
  "simulated_news_cited",
  "exported_at",
] as const;

/** One row per compared venue quote; the discrepancy-level fields repeat on each row. */
export function reportCsv(record: ReportRecord): string {
  const evidence = record.explanation.cited_evidence
    .map((e) => `${e.title ?? e.source_ref} [${e.source_id}${e.simulated ? ", simulated" : ""}] @ ${e.available_at}`)
    .join("; ");
  const rows = record.venues.map((v) => ({
    discrepancy_id: record.discrepancy_id,
    event: record.event,
    outcome: record.outcome,
    origin: record.origin,
    venue: v.venue,
    implied_probability: v.implied_probability,
    quoted_at: v.quoted_at,
    age_at_observation_seconds: v.age_at_observation_seconds,
    divergence: record.divergence,
    observed_at: record.observed_at,
    detected_at: record.detected_at,
    threshold_ref: record.threshold_ref,
    demo_threshold: record.flags.demo_threshold,
    screening_label: record.flags.screening_label,
    explanation_state: record.explanation.state,
    classification: record.explanation.classification,
    confidence: record.explanation.confidence,
    cited_evidence: evidence,
    simulated_market_data: record.flags.simulated_market_data,
    simulated_news_cited: record.flags.simulated_news_cited,
    exported_at: record.exported_at,
  }));
  const lines = [CSV_COLUMNS.join(","), ...rows.map((r) => CSV_COLUMNS.map((c) => cell(r[c])).join(","))];
  return lines.join("\r\n") + "\r\n";
}

export function exportFilename(record: ReportRecord, extension: "json" | "csv"): string {
  return `edgewise-discrepancy-${record.discrepancy_id}-${record.origin}.${extension}`;
}

/** Hand the text to the browser as a download. Nothing leaves the machine. */
export function download(text: string, filename: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
