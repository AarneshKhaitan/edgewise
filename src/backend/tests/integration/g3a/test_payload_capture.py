"""The payload store joined to the database: ordering, reject-on-read and the orphan sweep (B-13, B-15)."""

import os
import stat
import time
from datetime import timedelta

import psycopg
import pytest

from app.ingest.capture import record_response
from app.ingest.payload_store import (
    PayloadCorrupt,
    PayloadMissing,
    PayloadStore,
    SweepRefused,
    sweep_orphans,
)
from app.models.integrity import APP_ROLE
from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("BR-03", "BR-04", level="foundation"),
]

DAY = timedelta(days=1)


@pytest.fixture
def store(tmp_path) -> PayloadStore:
    return PayloadStore(tmp_path / "blobs")


@pytest.fixture
def url(database_at) -> str:
    return database_at("head")  # a database of its own: the sweep refuses if any session is live


def _ok_attempt(conn, state="active"):
    sid, pid = rows.new_session(conn, "active"), rows.new_provider(conn)
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "ok")
    for step in rows.PATH[state][2:]:
        rows.advance(conn, sid, step)
    return sid, aid


# --- bytes before commit --------------------------------------------------------------------------


def test_bytes_are_in_the_store_before_the_row_commits(url, store):
    with connect(url) as writer, connect(url, autocommit=True) as observer:
        sid, aid = _ok_attempt(writer)
        writer.commit()
        rid = record_response(
            writer, store, attempt_id=aid, session_id=sid, received_at=rows.T1, body=b"body-1"
        )
        ref = writer.execute(
            "SELECT payload_ref FROM poll_responses WHERE id = %s", (rid,)
        ).fetchone()[0]
        # Not yet committed: the blob is already durable, the row is invisible to anyone else.
        assert store.exists(ref)
        assert (
            observer.execute(
                "SELECT count(*) FROM poll_responses WHERE id = %s", (rid,)
            ).fetchone()[0]
            == 0
        )
        writer.commit()
        assert (
            observer.execute(
                "SELECT count(*) FROM poll_responses WHERE id = %s", (rid,)
            ).fetchone()[0]
            == 1
        )
    assert store.read(ref) == b"body-1"


def test_a_refused_insert_leaves_an_orphan_blob_not_a_dangling_reference(url, store):
    """The session sealed first: the row is refused, the blob stays, nothing points at nothing."""
    with connect(url, autocommit=True) as conn:
        sid, aid = _ok_attempt(conn)
        rows.new_response(conn, aid, sid, body=b"already there")
        rows.advance(conn, sid, "closing")
        rows.advance(conn, sid, "draining")
        rows.advance(conn, sid, "sealed")
        with pytest.raises(
            psycopg.errors.ObjectNotInPrerequisiteState, match="captures are closed"
        ):
            record_response(
                conn, store, attempt_id=aid, session_id=sid, received_at=rows.T1, body=b"too late"
            )
        late_ref = "sha256:" + rows.sha(b"too late").hex()
        assert store.exists(late_ref)  # orphan
        assert (
            conn.execute(
                "SELECT count(*) FROM poll_responses WHERE payload_ref = %s", (late_ref,)
            ).fetchone()[0]
            == 0
        )


def test_if_the_store_write_fails_no_row_is_written(url, store, monkeypatch):
    with connect(url, autocommit=True) as conn:
        sid, aid = _ok_attempt(conn)

        def broken(_data):
            raise OSError("disk full")

        monkeypatch.setattr(store, "put", broken)
        with pytest.raises(OSError, match="disk full"):
            record_response(
                conn, store, attempt_id=aid, session_id=sid, received_at=rows.T1, body=b"x"
            )
        assert (
            conn.execute(
                "SELECT count(*) FROM poll_responses WHERE attempt_id = %s", (aid,)
            ).fetchone()[0]
            == 0
        )


def test_a_gzip_response_is_recorded_with_its_encoding_and_digest_of_the_stored_form(url, store):
    import gzip

    original = b'{"a": 1}' * 50
    wire = gzip.compress(original)
    with connect(url, autocommit=True) as conn:
        sid, aid = _ok_attempt(conn)
        rid = record_response(
            conn,
            store,
            attempt_id=aid,
            session_id=sid,
            received_at=rows.T1,
            body=wire,
            content_encoding="gzip",
        )
        digest, ref, enc = conn.execute(
            "SELECT body_sha256, payload_ref, content_encoding FROM poll_responses WHERE id = %s",
            (rid,),
        ).fetchone()
    assert enc == "gzip" and digest == rows.sha(wire) and ref == rows.ref_of(digest)
    assert store.read_decoded(ref, enc) == original


# --- reject on read, against a stored row ------------------------------------------------------------


def test_a_row_whose_blob_vanished_or_changed_is_rejected_on_read(url, store):
    with connect(url, autocommit=True) as conn:
        sid, aid = _ok_attempt(conn)
        rid = record_response(
            conn, store, attempt_id=aid, session_id=sid, received_at=rows.T1, body=b"precious"
        )
        ref = conn.execute(
            "SELECT payload_ref FROM poll_responses WHERE id = %s", (rid,)
        ).fetchone()[0]

    path = store.path_for(ref)
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    path.write_bytes(b"swapped")
    with pytest.raises(PayloadCorrupt):
        store.read(ref)
    path.unlink()
    with pytest.raises(PayloadMissing):
        store.read(ref)


# --- B-15: the orphan sweep ------------------------------------------------------------------------------


def _age(store, ref, days):
    path = store.path_for(ref)
    old = time.time() - days * 86400
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    os.utime(path, (old, old))


@pytest.mark.path("21", "rejection")
def test_path_21_the_sweep_deletes_an_old_orphan_and_never_a_referenced_blob(url, store):
    with connect(url, autocommit=True) as conn:
        sid, aid = _ok_attempt(conn)
        rid = record_response(
            conn, store, attempt_id=aid, session_id=sid, received_at=rows.T1, body=b"kept"
        )
        referenced = conn.execute(
            "SELECT payload_ref FROM poll_responses WHERE id = %s", (rid,)
        ).fetchone()[0]
        orphan = store.put(b"orphan, old").ref
        young = store.put(b"orphan, young").ref
        _age(store, referenced, 400)  # old, but referenced
        _age(store, orphan, 400)
        for step in ("closing", "draining", "sealed"):
            rows.advance(conn, sid, step)

        deleted = sweep_orphans(conn, store, min_age=30 * DAY)

    assert deleted == [orphan]
    assert store.exists(referenced), "a referenced blob must never be swept, however old"
    assert store.exists(young), "a blob younger than min_age must survive"
    assert not store.exists(orphan)
    assert store.read(referenced) == b"kept"


@pytest.mark.path("21", "rejection")
@pytest.mark.parametrize("state", ["active", "closing", "draining"])
def test_path_21_the_sweep_refuses_while_a_session_could_still_be_writing(url, store, state):
    with connect(url, autocommit=True) as conn:
        rows.new_session(conn, state)
        orphan = store.put(b"in flight").ref
        _age(store, orphan, 400)
        with pytest.raises(SweepRefused, match="could still be writing"):
            sweep_orphans(conn, store, min_age=DAY)
    assert store.exists(orphan)


@pytest.mark.path("21", "rejection")
def test_path_21_the_sweep_is_a_privileged_task_refused_to_the_application_role(url, store):
    with connect(url, autocommit=True) as conn:
        orphan = store.put(b"someone else's").ref
        _age(store, orphan, 400)
        conn.execute(f"SET ROLE {APP_ROLE}")
        with pytest.raises(SweepRefused, match="privileged"):
            sweep_orphans(conn, store, min_age=DAY)
    assert store.exists(orphan)


def test_the_sweep_reports_nothing_to_do_on_an_empty_store(url, store):
    with connect(url, autocommit=True) as conn:
        assert sweep_orphans(conn, store, min_age=DAY) == []
