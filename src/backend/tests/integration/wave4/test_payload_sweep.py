"""MR-A's payload-store registration (WAVE-04-ACCEPTANCE §2.2 decision 4)."""

from __future__ import annotations

import hashlib
import os
import stat
import time
from datetime import timedelta

import pytest

from app.ingest.payload_store import PayloadStore, sweep_orphans
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("RES-01", level="foundation")]


def _age(store: PayloadStore, ref: str, *, days: int) -> None:
    path = store.path_for(ref)
    old = time.time() - days * 86400
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    os.utime(path, (old, old))


def _put(store: PayloadStore, body: bytes) -> tuple[bytes, str]:
    stored = store.put(body)
    return hashlib.sha256(body).digest(), stored.ref


def test_mr_a_payload_references_survive_an_old_orphan_sweep(database_at, tmp_path):
    """A blob referenced only by any MR-A source is never considered an orphan."""
    store = PayloadStore(tmp_path / "blobs")
    evidence_digest, evidence_ref = _put(store, b"evidence")
    packet_digest, packet_ref = _put(store, b"canonical packet")
    artifact_digest, artifact_ref = _put(store, b"provider response")
    orphan = store.put(b"old orphan").ref

    with connect(database_at("head"), autocommit=True) as conn:
        evidence_id = conn.execute(
            "INSERT INTO evidence_items "
            "(source_id, source_ref, first_observed_at, body_sha256, payload_ref) "
            "VALUES ('fixture', 'sweep-evidence', now(), %s, %s) RETURNING id",
            (evidence_digest, evidence_ref),
        ).fetchone()[0]
        packet_id = conn.execute(
            "INSERT INTO explanation_request_packets "
            "(packet_sha256, canonical_bytes, tokenizer_ref, token_count, prompt_ref, schema_ref, "
            "model_ref, counted_at) VALUES (%s, %s, 'fixture', 16, 'prompt', 'schema', 'model', now()) "
            "RETURNING packet_sha256",
            (packet_digest, len(b"canonical packet")),
        ).fetchone()[0]
        artifact_id = conn.execute(
            "INSERT INTO llm_response_artifacts "
            "(response_sha256, byte_length, http_status, received_at) VALUES (%s, %s, 200, now()) "
            "RETURNING response_sha256",
            (artifact_digest, len(b"provider response")),
        ).fetchone()[0]

        assert (
            conn.execute(
                "SELECT count(*) FROM evidence_items WHERE id = %s", (evidence_id,)
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM explanation_request_packets WHERE packet_sha256 = %s",
                (packet_id,),
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM llm_response_artifacts WHERE response_sha256 = %s",
                (artifact_id,),
            ).fetchone()[0]
            == 1
        )

        for ref in (evidence_ref, packet_ref, artifact_ref, orphan):
            _age(store, ref, days=31)
        deleted = sweep_orphans(conn, store, min_age=timedelta(days=30))

    assert deleted == [orphan]
    for ref in (evidence_ref, packet_ref, artifact_ref):
        assert store.exists(ref), f"referenced blob {ref} was swept"
