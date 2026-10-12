"""B-16a: a LOCAL, disposable restore drill. It does NOT claim DATA-02.

pg_dump a populated database, restore it into a fresh disposable one, and verify that the schema
and the payload store round-trip: row counts, primary keys and body_sha256 match, the guards
survived, and EVERY payload_ref resolves in the store and hashes to its digest. Matching row
counts alone would pass with a store full of dangling references, so the references are the
point.

B-16b -- a real drill against the D6 backup target, with measured recovery objectives -- waits
for D6 and is what DATA-02 and QP M10 need. Until then DATA-02 stays at foundation.
"""

import gzip
import os
import shutil
import subprocess

import pytest

from app.ingest.capture import record_response
from app.ingest.payload_store import PayloadError, PayloadStore
from tests.support import rows
from tests.support.db import (
    connect,
    create_disposable,
    database_name,
    drop_disposable,
)

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-02", level="foundation"),
]

TABLES = [
    "collection_sessions",
    "providers",
    "poll_attempts",
    "poll_attempt_results",
    "poll_responses",
]


def _tooling():
    """('local', None) with pg_dump on PATH, else ('docker', container) via the compose Postgres."""
    if shutil.which("pg_dump") and shutil.which("psql"):
        return "local", None
    docker = shutil.which("docker")
    if docker:
        out = subprocess.run(
            [docker, "ps", "--filter", "publish=5432", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.split()
        if out:
            return "docker", out[0]
    return None


def _dump(kind, container, url) -> bytes:
    name = database_name(url)
    cmd = (
        ["pg_dump", "--no-owner", f"--dbname={url}"]
        if kind == "local"
        else ["docker", "exec", container, "pg_dump", "-U", "postgres", "--no-owner", "-d", name]
    )
    return subprocess.run(cmd, capture_output=True, check=True).stdout


def _restore(kind, container, url, sql: bytes) -> None:
    name = database_name(url)
    cmd = (
        ["psql", "-v", "ON_ERROR_STOP=1", f"--dbname={url}", "-q"]
        if kind == "local"
        else [
            "docker",
            "exec",
            "-i",
            container,
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "postgres",
            "-d",
            name,
            "-q",
        ]
    )
    subprocess.run(cmd, input=sql, capture_output=True, check=True)


def _populate(url, store):
    with connect(url, autocommit=True) as c:
        pid = rows.new_provider(c)
        sealed = rows.new_session(c, "active")
        plain = rows.new_attempt(c, sealed, pid)
        rows.new_result(c, plain, sealed, "ok")
        record_response(
            c,
            store,
            attempt_id=plain,
            session_id=sealed,
            received_at=rows.T1,
            body=b'{"plain": true}',
        )
        zipped = rows.new_attempt(c, sealed, pid)
        rows.new_result(c, zipped, sealed, "ok")
        record_response(
            c,
            store,
            attempt_id=zipped,
            session_id=sealed,
            received_at=rows.T1,
            body=gzip.compress(b'{"zipped": true}' * 20),
            content_encoding="gzip",
        )
        rows.new_result(c, rows.new_attempt(c, sealed, pid), sealed, "timeout")
        rows.new_attempt(c, sealed, pid)  # no result: counted as no_result_at_seal
        for step in ("closing", "draining", "sealed"):
            rows.advance(c, sealed, step)
        rows.new_session(c, "failed")
        rows.new_session(c, "planned")


def _snapshot(url):
    with connect(url, autocommit=True) as c:
        counts = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}
        pks = {
            "collection_sessions": sorted(
                r[0] for r in c.execute("SELECT id FROM collection_sessions").fetchall()
            ),
            "poll_attempts": sorted(
                r[0] for r in c.execute("SELECT id FROM poll_attempts").fetchall()
            ),
            "poll_attempt_results": sorted(
                r[0] for r in c.execute("SELECT attempt_id FROM poll_attempt_results").fetchall()
            ),
            "poll_responses": sorted(
                r[0] for r in c.execute("SELECT id FROM poll_responses").fetchall()
            ),
        }
        digests = sorted(
            (bytes(r[0]), r[1], r[2])
            for r in c.execute(
                "SELECT body_sha256, payload_ref, content_encoding FROM poll_responses"
            ).fetchall()
        )
        triggers = sorted(
            r[0]
            for r in c.execute("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal").fetchall()
        )
    return {"counts": counts, "pks": pks, "digests": digests, "triggers": triggers}


def verify_restore(source_url, restored_url, store) -> list[str]:
    """Every way the restore differs from the source or leaves a reference unresolvable."""
    problems: list[str] = []
    a, b = _snapshot(source_url), _snapshot(restored_url)
    for key in ("counts", "pks", "digests", "triggers"):
        if a[key] != b[key]:
            problems.append(f"{key} differ after restore")
    with connect(restored_url, autocommit=True) as c:
        refs = c.execute(
            "SELECT payload_ref, body_sha256, content_encoding FROM poll_responses"
        ).fetchall()
    for ref, digest, encoding in refs:
        try:
            stored = store.read(ref)  # resolves AND hashes to the reference
            store.read_decoded(ref, encoding)
        except PayloadError as exc:
            problems.append(f"{ref}: {exc}")
            continue
        if "sha256:" + bytes(digest).hex() != ref:
            problems.append(f"{ref}: body_sha256 does not match payload_ref")
        if len(stored) == 0:
            problems.append(f"{ref}: empty body")
    return problems


@pytest.fixture
def drill(database_at, server_url, tmp_path):
    tooling = _tooling()
    if tooling is None:
        pytest.skip("neither pg_dump/psql nor a running Postgres container is available")
    store = PayloadStore(tmp_path / "blobs")
    source = database_at("head")
    _populate(source, store)
    name, restored = create_disposable(server_url)
    try:
        _restore(*tooling, restored, _dump(*tooling, source))
        yield source, restored, store
    finally:
        drop_disposable(server_url, name)


def test_a_pg_dump_restore_round_trips_the_schema_and_every_payload_reference(drill):
    source, restored, store = drill
    assert verify_restore(source, restored, store) == []


def test_the_restored_database_still_enforces_the_guards(drill):
    _, restored, _ = drill
    import psycopg

    with connect(restored, autocommit=True) as c:
        sealed = c.execute("SELECT id FROM collection_sessions WHERE state = 'sealed'").fetchone()[
            0
        ]
        with pytest.raises(psycopg.errors.RestrictViolation, match="terminal"):
            c.execute(
                "UPDATE collection_sessions SET planned_end = planned_end WHERE id = %s", (sealed,)
            )
        with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
            c.execute("UPDATE poll_responses SET received_at = now()")
        counts = c.execute(
            "SELECT attempts, results, responses, failed_results, no_result_at_seal "
            "FROM session_capture_counts WHERE session_id = %s",
            (sealed,),
        ).fetchone()
    assert counts == (4, 3, 2, 1, 1)


def test_negative_control_a_missing_blob_is_caught_where_row_counts_would_pass(drill):
    """Prove the drill can fail: remove one blob, keep every row, and watch it object."""
    source, restored, store = drill
    with connect(restored, autocommit=True) as c:
        ref = c.execute("SELECT payload_ref FROM poll_responses ORDER BY id LIMIT 1").fetchone()[0]
    path = store.path_for(ref)
    os.chmod(path, 0o666)
    path.unlink()

    problems = verify_restore(source, restored, store)
    assert any(ref in p and "not in the store" in p for p in problems)
    assert _snapshot(source)["counts"] == _snapshot(restored)["counts"]  # counts alone: still green
