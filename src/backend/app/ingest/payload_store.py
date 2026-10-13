"""Content-addressed, write-once store for raw provider payloads (Record 3.6).

A payload_ref is "sha256:<hex>", stored at <root>/<hex[:2]>/<hex>. The ref IS the digest, so a
row cannot be repointed at different bytes: pointing it elsewhere needs a digest that is not
the hash of those bytes, and the store rejects that on read.

  * Write-once. A blob is never overwritten; writing the same bytes again is a no-op that
    verifies what is already there.
  * Reject on read. A missing blob, or bytes that do not hash to their reference, are errors
    -- never a silent empty body.
  * Bytes before commit. Callers write the blob BEFORE the database transaction commits
    (app.ingest.capture.record_response). If the commit then fails the result is an orphan
    blob: harmless, content-addressed and collectable. The reverse order would leave a
    dangling reference, which is corruption.
  * Orphan sweep. An operator task deleting unreferenced blobs older than a configured age.
    Privileged, never run while a session could still be writing.

Adapters request Accept-Encoding: identity, so the body as received is the body as stored.
content_encoding is non-null only on the fallback path, where the compressed bytes are stored
as received and the digest covers the stored form.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import stat
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse

import psycopg

from app.models.integrity import APP_ROLE

REF_RE = re.compile(r"^sha256:([0-9a-f]{64})$")


class PayloadError(Exception):
    """Base for payload-store failures."""


class InvalidPayloadRef(PayloadError):
    pass


class PayloadMissing(PayloadError):
    """A referenced blob is not in the store: a dangling reference."""


class PayloadCorrupt(PayloadError):
    """The bytes stored under a reference do not hash to it."""


class SweepRefused(PayloadError):
    """The orphan sweep was asked to run where it must not."""


@dataclass(frozen=True)
class StoredPayload:
    ref: str
    digest: bytes
    size: int


def ref_for(digest: bytes) -> str:
    return "sha256:" + digest.hex()


def _hex_of(ref: str) -> str:
    match = REF_RE.match(ref or "")
    if not match:
        raise InvalidPayloadRef(f"not a payload reference: {ref!r}")
    return match.group(1)


class PayloadStore:
    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root)

    @classmethod
    def from_uri(cls, uri: str) -> PayloadStore:
        """A plain directory path, or a file:// URI. Other schemes are not supported yet."""
        parsed = urlparse(uri)
        if parsed.scheme in ("", "file") or (len(parsed.scheme) == 1 and os.name == "nt"):
            if parsed.scheme == "file":
                path = unquote(parsed.path)
                if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
                    path = path[1:]
                return cls(path)
            return cls(uri)
        raise PayloadError(f"unsupported blob store scheme {parsed.scheme!r}")

    def path_for(self, ref: str) -> Path:
        hex_digest = _hex_of(ref)
        return self.root / hex_digest[:2] / hex_digest

    def exists(self, ref: str) -> bool:
        return self.path_for(ref).is_file()

    # --- write -------------------------------------------------------------------------------

    def put(self, data: bytes) -> StoredPayload:
        """Store `data` as received. Idempotent for identical bytes; never overwrites."""
        digest = hashlib.sha256(data).digest()
        ref = ref_for(digest)
        final = self.path_for(ref)
        final.parent.mkdir(parents=True, exist_ok=True)
        tmp = final.with_name(f"{final.name}.tmp-{uuid.uuid4().hex}")
        try:
            with open(tmp, "xb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.link(tmp, final)  # atomic, and refuses to replace an existing blob
            except FileExistsError:
                self._verify_existing(ref)
            else:
                # Drop the temp name first: on Windows a hard link shares the read-only
                # attribute, and a read-only file cannot be unlinked.
                tmp.unlink()
                os.chmod(final, stat.S_IREAD)  # write-once, as far as the filesystem can say
        finally:
            if tmp.exists():
                tmp.unlink()
        return StoredPayload(ref=ref, digest=digest, size=len(data))

    def _verify_existing(self, ref: str) -> None:
        """A blob already under this ref must hash to it; otherwise the store is corrupt."""
        self.read(ref)

    # --- read --------------------------------------------------------------------------------

    def read(self, ref: str) -> bytes:
        """The stored bytes, verified against their reference. Rejects missing and mismatched."""
        path = self.path_for(ref)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise PayloadMissing(f"{ref} is referenced but not in the store") from None
        if ref_for(hashlib.sha256(data).digest()) != ref:
            raise PayloadCorrupt(f"bytes stored under {ref} do not hash to it")
        return data

    def read_decoded(self, ref: str, content_encoding: str | None) -> bytes:
        """The body after undoing any content-coding recorded alongside the reference."""
        data = self.read(ref)
        if content_encoding in (None, "", "identity"):
            return data
        if content_encoding == "gzip":
            return gzip.decompress(data)
        raise PayloadError(f"unsupported content-encoding {content_encoding!r}")

    # --- enumerate / sweep -------------------------------------------------------------------

    def iter_blobs(self) -> Iterator[tuple[str, Path, float]]:
        """(ref, path, mtime) for every complete blob; in-progress temp files are skipped."""
        if not self.root.exists():
            return
        for path in self.root.glob("??/*"):
            if REF_RE.match("sha256:" + path.name) and path.is_file():
                yield "sha256:" + path.name, path, path.stat().st_mtime


def _is_operator(conn: psycopg.Connection) -> bool:
    """False for the application role (or a non-superuser member of it)."""
    return conn.execute(
        "SELECT NOT (current_user = %(role)s OR (NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)"
        " AND pg_has_role(current_user, %(role)s, 'MEMBER')))",
        {"role": APP_ROLE},
    ).fetchone()[0]


# Every column that references a blob (record §8.2, A-43). A meta-test reconciles this against the
# catalog in both directions, so a new `*payload_ref` column fails the build until it is registered
# here and a removed one fails too. The sweep and the restore drill both read this one list.
PAYLOAD_REF_SOURCES: tuple[tuple[str, str], ...] = (
    ("poll_responses", "payload_ref"),
    ("poll_attempt_results", "response_payload_ref"),  # the Wave 2 defect: never swept-protected
    ("evidence_items", "payload_ref"),
    ("explanation_request_packets", "payload_ref"),
    ("llm_response_artifacts", "payload_ref"),
)

# Anything that could be between `put()` and its referencing commit (A-44, path 193; revision 2.13
# row 6). Poll attempts count only in a session that is not sealed or failed: a sealed session's
# no_result_at_seal attempts are permanent and must not block the sweep forever. A current lease
# counts while its run is running; terminalize_run supersedes it first, so a terminal run has none.
LIVENESS_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "a capture session is active, closing or draining",
        "SELECT count(*) FROM collection_sessions WHERE state IN ('active', 'closing', 'draining')",
    ),
    (
        "an explanation job is running",
        "SELECT count(*) FROM explanation_jobs WHERE state = 'running'",
    ),
    (
        "an attempt has no result",
        (
            "SELECT (SELECT count(*) FROM explanation_attempts a WHERE NOT EXISTS ("
            "SELECT 1 FROM explanation_attempt_results r "
            "WHERE r.job_id = a.job_id AND r.attempt_no = a.attempt_no)) "
            "+ (SELECT count(*) FROM poll_attempts a JOIN collection_sessions s ON s.id = a.session_id "
            "WHERE s.state NOT IN ('sealed', 'failed') AND NOT EXISTS ("
            "SELECT 1 FROM poll_attempt_results r WHERE r.attempt_id = a.id))"
        ),
    ),
    (
        "a budget reservation has no settlement",
        (
            "SELECT count(*) FROM budget_reservations b WHERE NOT EXISTS ("
            "SELECT 1 FROM budget_reservation_settlements s WHERE s.reservation_id = b.id)"
        ),
    ),
    (
        "a running backtest holds a current lease",
        (
            "SELECT count(*) FROM run_leases l JOIN backtest_runs r ON r.id = l.run_id "
            "WHERE l.superseded_at IS NULL AND r.state = 'running'"
        ),
    ),
)


def _union(sources=PAYLOAD_REF_SOURCES) -> str:
    return " UNION ALL ".join(
        f"SELECT {column} AS ref, '{table}.{column}' AS source FROM {table} "
        f"WHERE {column} IS NOT NULL"
        for table, column in sources
    )


def live_writers(conn: psycopg.Connection) -> list[str]:
    """Each liveness condition that currently holds, with its count."""
    found = []
    for name, sql in LIVENESS_CHECKS:
        n = conn.execute(sql).fetchone()[0]
        if n:
            found.append(f"{name} ({n})")
    return found


def sweep_orphans(
    conn: psycopg.Connection,
    store: PayloadStore,
    *,
    min_age: timedelta,
    now: float | None = None,
) -> list[str]:
    """Delete blobs no registered column references and that are at least `min_age` old.

    Privileged: refused for the application role (path 198). Refused while anything could still be
    mid-write (path 193). A blob referenced from any of the five sources is never deleted, however
    old (path 194).

    `min_age` is what actually covers the window between `put()` and the commit that references the
    blob: a worker that has written bytes and committed nothing is invisible to every liveness query.
    It must exceed the longest such window — the slowest provider call plus settlement for an
    explanation, a whole poll for capture — so operators pass hours, never seconds; a blob younger
    than it is kept whether referenced or not (path 195).
    """
    if not _is_operator(conn):
        raise SweepRefused("the orphan sweep is a privileged operator task")
    live = live_writers(conn)
    if live:
        raise SweepRefused(
            "something could still be writing; sweep only a quiescent store: " + "; ".join(live)
        )
    referenced = {r[0] for r in conn.execute(f"SELECT ref FROM ({_union()}) refs").fetchall()}
    cutoff = (time.time() if now is None else now) - min_age.total_seconds()
    deleted: list[str] = []
    for ref, path, mtime in list(store.iter_blobs()):
        if ref in referenced or mtime > cutoff:
            continue
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        path.unlink()
        deleted.append(ref)
    return deleted


@dataclass(frozen=True)
class ReferenceReport:
    """The restore drill's result (A-46): per-source counts, and each failure by its own name."""

    counts: dict[str, int]
    missing: list[tuple[str, str]]  # (source, ref): referenced, but no object in the store
    corrupt: list[tuple[str, str]]  # (source, ref): an object whose bytes do not hash to the ref

    @property
    def ok(self) -> bool:
        return not self.missing and not self.corrupt


def verify_references(conn: psycopg.Connection, store: PayloadStore) -> ReferenceReport:
    """Re-read and re-hash every referenced artifact across all five sources."""
    counts = {f"{table}.{column}": 0 for table, column in PAYLOAD_REF_SOURCES}
    missing: list[tuple[str, str]] = []
    corrupt: list[tuple[str, str]] = []
    for ref, source in conn.execute(
        f"SELECT ref, source FROM ({_union()}) refs ORDER BY source, ref"
    ):
        counts[source] += 1
        try:
            store.read(ref)
        except PayloadMissing:
            missing.append((source, ref))
        except PayloadCorrupt:
            corrupt.append((source, ref))
    return ReferenceReport(counts, missing, corrupt)
