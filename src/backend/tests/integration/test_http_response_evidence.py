"""HTTP response metadata/body references are append-only capture evidence."""

import hashlib

import pytest

from app.ingest.capture_worker import _write_result
from app.ingest.payload_store import PayloadStore
from tests.support import rows
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]


def test_http_error_body_headers_and_quota_are_retained(database_at, tmp_path):
    url = database_at("head")
    payload = b'{"error":"rate limited"}'
    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "active")
        provider_id = rows.new_provider(conn)
        attempt_id = rows.new_attempt(conn, session_id, provider_id)
        store = PayloadStore(tmp_path / "http-evidence")
        _write_result(
            conn,
            attempt_id=attempt_id,
            session_id=session_id,
            outcome="rate_limited",
            completed_at=rows.T1,
            status=429,
            error_class="http_429",
            store=store,
            response_headers={"x-requests-used": "4", "x-requests-last": "1"},
            response_payload=(payload, None),
        )
        digest, ref, headers = conn.execute(
            "SELECT response_sha256, response_payload_ref, response_headers "
            "FROM poll_attempt_results WHERE attempt_id=%s",
            (attempt_id,),
        ).fetchone()
        assert digest == hashlib.sha256(payload).digest()
        assert ref == "sha256:" + digest.hex()
        assert store.read(ref) == payload
        assert headers == {"x-requests-used": "4", "x-requests-last": "1"}
