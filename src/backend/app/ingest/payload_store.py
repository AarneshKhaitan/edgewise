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


def sweep_orphans(
    conn: psycopg.Connection,
    store: PayloadStore,
    *,
    min_age: timedelta,
    now: float | None = None,
) -> list[str]:
    """Delete blobs no response references and that are at least `min_age` old.

    Privileged: refused for the application role. Refused while any session could still be
    writing (active, closing or draining), because a blob written before its row commits is
    briefly unreferenced and must not be swept. A referenced blob is never deleted, however old.
    """
    if not _is_operator(conn):
        raise SweepRefused("the orphan sweep is a privileged operator task")
    live = conn.execute(
        "SELECT count(*) FROM collection_sessions WHERE state IN ('active', 'closing', 'draining')"
    ).fetchone()[0]
    if live:
        raise SweepRefused(
            f"{live} session(s) could still be writing; sweep only a quiescent store"
        )

    referenced = {
        r[0]
        for r in conn.execute(
            "SELECT payload_ref FROM poll_responses "
            "UNION ALL SELECT payload_ref FROM evidence_items "
            "UNION ALL SELECT payload_ref FROM explanation_request_packets "
            "UNION ALL SELECT payload_ref FROM llm_response_artifacts"
        ).fetchall()
    }
    cutoff = (time.time() if now is None else now) - min_age.total_seconds()
    deleted: list[str] = []
    for ref, path, mtime in list(store.iter_blobs()):
        if ref in referenced or mtime > cutoff:
            continue
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        path.unlink()
        deleted.append(ref)
    return deleted
