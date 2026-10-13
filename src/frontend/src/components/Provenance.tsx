import type { ReactNode } from "react";
import type { ResponseMetadata } from "../api/types";
import { POLL_SECONDS } from "../lib/dataSource";
import { formatClock, formatTime, formatVersion } from "../lib/format";

/** A page title with, on the right, when the data on screen was fetched and how it refreshes. */
export function PageHeader({
  title,
  intro,
  updatedAt,
  refreshing,
  polls = true,
}: {
  title: string;
  intro?: ReactNode;
  updatedAt?: number;
  refreshing?: boolean;
  polls?: boolean;
}) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {intro && <p className="page-intro">{intro}</p>}
      </div>
      {updatedAt ? (
        <p className="refresh-stamp" aria-live="off">
          <span className={`refresh-dot${refreshing ? " is-refreshing" : ""}`} aria-hidden="true" />
          Fetched {formatClock(updatedAt)}
          {polls && <span className="muted"> · refreshes every {POLL_SECONDS} s</span>}
        </p>
      ) : null}
    </header>
  );
}

/** ResponseMetadata (Record 2.2): the versions a response was produced under. Null is not zero. */
export function Provenance({ metadata }: { metadata: ResponseMetadata }) {
  const rows: [string, string][] = [
    ["Generated", formatTime(metadata.generated_at)],
    ["Configuration", formatVersion(metadata.config_version)],
    ["Derivation", formatVersion(metadata.derivation_version)],
    ["Identity", formatVersion(metadata.identity_version)],
    ["Detector", formatVersion(metadata.detector_version)],
  ];
  if (metadata.run_id !== null) rows.push(["Run", String(metadata.run_id)]);
  if (metadata.manifest_ref !== null) rows.push(["Manifest", metadata.manifest_ref]);
  return (
    <details className="provenance">
      <summary>Response provenance</summary>
      <dl className="provenance-list">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd className={v === "Not recorded yet" ? "is-unrecorded" : undefined}>{v}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
