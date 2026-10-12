"""Evidence retrieval and snapshot recording (record §5, criteria A-12, A-13, A-14).

The pipeline's tools are deterministic application stages: retrieve candidates, drop anything
first available after the cutoff, store each body, freeze the set as a snapshot. The database
refuses a late or back-dated item anyway (paths 80, 81); filtering here keeps the refusal for
genuine defects rather than for ordinary late news. MR-A ships no live evidence index — only the
protocol and a fixture source.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import psycopg

from app.ingest.payload_store import PayloadStore


@dataclass(frozen=True)
class EvidenceCandidate:
    source_id: str
    source_ref: str
    title: str | None
    body: bytes
    published_at: datetime | None
    first_observed_at: datetime

    @property
    def available_at(self) -> datetime:
        """The later of publication and our first sight of it (record §5.1)."""
        if self.published_at is None:
            return self.first_observed_at
        return max(self.published_at, self.first_observed_at)


class EvidenceSource(Protocol):
    def candidates(self, *, episode_id: int, cutoff: datetime) -> Sequence[EvidenceCandidate]: ...


class FixtureEvidenceSource:
    """A fixed list of candidates. Counts its queries, so a test can prove none happened (A-6)."""

    def __init__(self, items: Sequence[EvidenceCandidate]):
        self._items = list(items)
        self.queries = 0

    def candidates(self, *, episode_id: int, cutoff: datetime) -> Sequence[EvidenceCandidate]:
        self.queries += 1
        return list(self._items)


def record_snapshot(
    conn: psycopg.Connection,
    store: PayloadStore,
    candidates: Sequence[EvidenceCandidate],
    *,
    cutoff: datetime,
    query_ref: str,
) -> int:
    """Store bodies first, then rows (write-then-reference), and freeze the in-cutoff set."""
    admitted = [c for c in candidates if c.available_at <= cutoff]
    stored = [(c, store.put(c.body)) for c in admitted]  # bytes are fsynced before any reference
    with conn.transaction():
        ids = []
        for candidate, blob in stored:
            conn.execute(
                "INSERT INTO evidence_items (source_id, source_ref, published_at, first_observed_at, "
                "title, body_sha256, payload_ref) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (source_id, source_ref) DO NOTHING",
                (
                    candidate.source_id,
                    candidate.source_ref,
                    candidate.published_at,
                    candidate.first_observed_at,
                    candidate.title,
                    blob.digest,
                    blob.ref,
                ),
            )
            ids.append(
                conn.execute(
                    "SELECT id FROM evidence_items WHERE source_id = %s AND source_ref = %s",
                    (candidate.source_id, candidate.source_ref),
                ).fetchone()[0]
            )
        ids = sorted(set(ids))
        snapshot = conn.execute(
            "INSERT INTO evidence_snapshots (cutoff_at, built_at, item_count, query_ref) "
            "VALUES (%s, now(), %s, %s) RETURNING id",
            (cutoff, len(ids), query_ref),
        ).fetchone()[0]
        for item in ids:
            conn.execute(
                "INSERT INTO evidence_snapshot_items (snapshot_id, evidence_item_id, cutoff_at, "
                "available_at) SELECT %s, id, %s, available_at FROM evidence_items WHERE id = %s",
                (snapshot, cutoff, item),
            )
    return snapshot
