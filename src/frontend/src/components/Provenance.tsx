import type { ReactNode } from "react";
import type { ResponseMetadata } from "../api/types";
import { POLL_SECONDS } from "../lib/dataSource";
import { formatClock, formatTime, formatVersion } from "../lib/format";

/** The masthead: a mast line (what this is, when the data was fetched, how it refreshes), then the title. */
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
      <div className="mast">
        <span className="mast-label">EDGEWISE release · experimental screening, provisional threshold</span>
        {updatedAt ? (
          <p className="refresh-stamp" aria-live="off">
            <span className={`refresh-dot${refreshing ? " is-refreshing" : ""}`} aria-hidden="true" />
            Fetched {formatClock(updatedAt)}
            {polls && <span className="muted"> · refreshes every {POLL_SECONDS} s</span>}
          </p>
        ) : null}
      </div>
      <h1>{title}</h1>
      {intro && <p className="page-intro">{intro}</p>}
    </header>
  );
}

/** ResponseMetadata (Record 2.2): what a response was produced under. The derivation, identity
 * and detector versions are not recorded by any route yet, so they are not shown. */
export function Provenance({ metadata }: { metadata: ResponseMetadata }) {
  const rows: [string, string][] = [
    ["Generated", formatTime(metadata.generated_at)],
    ["Configuration", formatVersion(metadata.config_version)],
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
