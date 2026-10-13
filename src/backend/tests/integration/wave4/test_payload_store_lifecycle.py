"""The payload-store lifecycle beyond MR-A (record §8.2; paths 193–195, 198; A-43, A-44, A-45).

The sweep reads one five-source inventory, refuses while anything could still be between `put()`
and its referencing commit, never deletes a referenced blob however old nor any blob younger than
`min_age`, and is an operator task. Each refusal names the condition that fired; the acceptance
case shows a quiescent store sweeps exactly its old orphans.
"""

from __future__ import annotations

import os
import re
import stat
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

import pytest

from app.ingest.payload_store import (
    LIVENESS_CHECKS,
    PAYLOAD_REF_SOURCES,
    PayloadStore,
    SweepRefused,
    live_writers,
    sweep_orphans,
)
from tests.support import evaluation as ev
from tests.support import explain as x
from tests.support import rows
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("RES-01", level="foundation")]

MIN_AGE = timedelta(days=30)


def _age(store: PayloadStore, ref: str, *, days: int = 31) -> None:
    path = store.path_for(ref)
    old = time.time() - days * 86400
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    os.utime(path, (old, old))


def _old(store: PayloadStore, body: bytes) -> str:
    ref = store.put(body).ref
    _age(store, ref)
    return ref


def _refused_naming(conn, store, condition: str) -> None:
    orphan = _old(store, f"orphan while {condition}".encode())
    with pytest.raises(SweepRefused, match=condition):
        sweep_orphans(conn, store, min_age=MIN_AGE)
    assert store.exists(orphan)  # refused before anything was deleted


@pytest.fixture
def store(tmp_path) -> PayloadStore:
    return PayloadStore(tmp_path / "blobs")


# --- path 193: the liveness gate, one refusal per condition ------------------------------------------


def test_the_gate_names_five_conditions():
    assert [name for name, _ in LIVENESS_CHECKS] == [
        "a capture session is active, closing or draining",
        "an explanation job is running",
        "an attempt has no result",
        "a budget reservation has no settlement",
        "a running backtest holds a current lease",
    ]


@pytest.mark.path("193", "rejection")
@pytest.mark.parametrize("state", ["active", "closing", "draining"])
def test_193_a_capture_session_that_could_write_refuses_the_sweep(fresh_db, store, state):
    with connect(fresh_db, autocommit=True) as conn:
        sid = rows.new_session(conn, "active")
        for step in ("closing", "draining")[: ("active", "closing", "draining").index(state)]:
            rows.advance(conn, sid, step)
        _refused_naming(conn, store, "a capture session is active, closing or draining")


@pytest.mark.path("193", "rejection")
def test_193_a_running_explanation_job_refuses_the_sweep(fresh_db, store):
    with connect(fresh_db, autocommit=True) as conn:
        x.ensure_money(conn)
        x.running_job(conn)
        _refused_naming(conn, store, "an explanation job is running")


@pytest.mark.path("193", "rejection")
def test_193_an_unsettled_attempt_and_its_reservation_refuse_the_sweep(fresh_db, store):
    with connect(fresh_db, autocommit=True) as conn:
        price = x.ensure_money(conn)
        job = x.running_job(conn)["job"]
        x.begin(conn, job, price)
        live = " | ".join(live_writers(conn))
        assert "an attempt has no result" in live
        assert "a budget reservation has no settlement" in live
        _refused_naming(conn, store, "an attempt has no result")


@pytest.mark.path("193", "rejection")
def test_193_a_result_less_poll_attempt_of_an_open_session_refuses_the_sweep(fresh_db, store):
    with connect(fresh_db, autocommit=True) as conn:
        sid = rows.new_session(conn, "active")
        rows.new_attempt(conn, sid, rows.new_provider(conn))
        assert "an attempt has no result (1)" in live_writers(conn)


@pytest.mark.path("193", "rejection")
def test_193_a_running_backtest_with_its_lease_refuses_the_sweep(fresh_db, store):
    ev.world(fresh_db)
    with connect(fresh_db, autocommit=True) as conn:
        _refused_naming(conn, store, "a running backtest holds a current lease")


def test_finished_work_does_not_hold_the_gate_forever(fresh_db, store):
    """The acceptance side of 193: a sealed session's result-less attempt and settled money do not
    keep the store locked; only what can still write does."""
    with connect(fresh_db, autocommit=True) as conn:
        sid = rows.new_session(conn, "active")
        rows.new_attempt(conn, sid, rows.new_provider(conn))  # never answered
        for step in ("closing", "draining", "sealed"):
            rows.advance(conn, sid, step)
        assert live_writers(conn) == []
        orphan = _old(store, b"swept once quiescent")
        assert sweep_orphans(conn, store, min_age=MIN_AGE) == [orphan]


@pytest.mark.path("193", "race")
def test_193_race_a_blob_put_after_the_gate_passed_survives_by_age(fresh_db, store):
    """A worker that writes bytes after the gate was checked is invisible to it; min_age keeps
    its blob until the referencing commit lands (A-44, A-45)."""
    with connect(fresh_db, autocommit=True) as conn:
        orphan = _old(store, b"old orphan")
        late: list[str] = []
        listed = store.iter_blobs

        def iter_then_write():
            blobs = list(listed())
            late.append(store.put(b"written between the gate and the walk").ref)
            yield from blobs
            yield from (b for b in listed() if b[0] == late[0])

        store.iter_blobs = iter_then_write
        assert sweep_orphans(conn, store, min_age=MIN_AGE) == [orphan]
        assert store.exists(late[0])  # unreferenced, and kept: it is younger than min_age


# --- paths 194 and 195: referenced or young is never deleted -------------------------------------------


def _reference_all_five(conn, store) -> dict[str, str]:
    """One old blob referenced ONLY from each source, through each table's real write path."""
    refs = {}
    sid = rows.new_session(conn, "active")
    attempt = rows.new_attempt(conn, sid, rows.new_provider(conn))
    body = b"wave 2 http error body"
    stored = store.put(body)
    rows.new_result(
        conn,
        attempt,
        sid,
        "http_error",
        response_sha256=stored.digest,
        response_payload_ref=stored.ref,
    )
    refs["poll_attempt_results.response_payload_ref"] = stored.ref
    response_attempt = rows.new_attempt(conn, sid, rows.new_provider(conn))
    rows.new_result(conn, response_attempt, sid, "ok")
    rows.new_response(conn, response_attempt, sid, b"poll response body")
    refs["poll_responses.payload_ref"] = store.put(b"poll response body").ref
    for step in ("closing", "draining", "sealed"):
        rows.advance(conn, sid, step)
    for name, kind in (
        ("evidence_items.payload_ref", "evidence"),
        ("explanation_request_packets.payload_ref", "packet"),
        ("llm_response_artifacts.payload_ref", "artifact"),
    ):
        body = f"{kind} bytes".encode()
        blob = store.put(body)
        if kind == "evidence":
            x.evidence_item(conn, body=body)
        elif kind == "packet":
            x.packet(conn, body=body)
        else:
            x.artifact(conn, body)
        refs[name] = blob.ref
    for ref in refs.values():
        _age(store, ref)
    return refs


@pytest.mark.path("194", "rejection")
def test_194_a_blob_referenced_from_any_of_the_five_sources_is_never_swept(fresh_db, store):
    with connect(fresh_db, autocommit=True) as conn:
        refs = _reference_all_five(conn, store)
        assert sorted(refs) == sorted(f"{t}.{c}" for t, c in PAYLOAD_REF_SOURCES)
        orphan = _old(store, b"the only orphan")
        assert sweep_orphans(conn, store, min_age=MIN_AGE) == [orphan]
    for source, ref in refs.items():
        assert store.exists(ref), f"{source} lost its blob"


@pytest.mark.path("194", "rejection")
def test_194_the_wave_2_response_payload_ref_is_protected(fresh_db, store):
    """The defect MR-D repairs: an HTTP-error body referenced only by poll_attempt_results."""
    with connect(fresh_db, autocommit=True) as conn:
        ref = _reference_all_five(conn, store)["poll_attempt_results.response_payload_ref"]
        assert (
            conn.execute(
                "SELECT count(*) FROM poll_responses WHERE payload_ref = %s", (ref,)
            ).fetchone()[0]
            == 0
        )
        sweep_orphans(conn, store, min_age=MIN_AGE)
    assert store.exists(ref)


@pytest.mark.path("195", "rejection")
def test_195_a_young_blob_is_kept_referenced_or_not(fresh_db, store):
    with connect(fresh_db, autocommit=True) as conn:
        young = store.put(b"written a moment ago").ref
        old = _old(store, b"a month old")
        assert sweep_orphans(conn, store, min_age=MIN_AGE) == [old]
        assert store.exists(young)
        assert sweep_orphans(conn, store, min_age=timedelta(0)) == [young]  # once old enough


# --- path 198: an operator task ---------------------------------------------------------------------


@pytest.mark.path("198", "rejection")
def test_198_the_application_role_cannot_sweep(fresh_db, store):
    orphan = _old(store, b"not the app's to delete")
    as_app = (
        fresh_db + ("&" if "?" in fresh_db else "?") + "options=" + quote("-c role=edgewise_app")
    )
    with (
        connect(as_app, autocommit=True) as conn,
        pytest.raises(SweepRefused, match="privileged operator task"),
    ):
        sweep_orphans(conn, store, min_age=MIN_AGE)
    assert store.exists(orphan)


# --- A-45: write-then-reference ---------------------------------------------------------------------


def test_a45_a_rolled_back_reference_leaves_an_age_protected_orphan(fresh_db, store):
    with connect(fresh_db, autocommit=True) as conn:
        blob = store.put(b"evidence whose row never commits")
        with pytest.raises(RuntimeError), conn.transaction():
            x.evidence_item(conn, body=b"evidence whose row never commits")
            raise RuntimeError("the referencing transaction fails after put()")
        refs = {
            r[0]
            for r in conn.execute(
                "SELECT payload_ref FROM evidence_items UNION ALL "
                "SELECT response_payload_ref FROM poll_attempt_results"
            ).fetchall()
        }
        assert blob.ref not in refs  # unreferenced: the row rolled back
        assert sweep_orphans(conn, store, min_age=MIN_AGE) == []  # and kept: younger than min_age
    assert store.exists(blob.ref)


APP = Path(__file__).resolve().parents[3] / "app"
# the reader formats a stored digest for display; it never writes a reference
DISPLAY_ONLY = {"api/postgres_readers.py"}
REFERENCE_COLUMNS = re.compile(
    r"INSERT\s+INTO\s+(poll_responses|poll_attempt_results|evidence_items|"
    r"explanation_request_packets|llm_response_artifacts)\b[^;]*?"
    r"(payload_ref|body_sha256|response_sha256|packet_sha256)",
    re.IGNORECASE | re.DOTALL,
)


def _modules():
    for path in APP.rglob("*.py"):
        if "alembic" in path.parts or "__pycache__" in path.parts:
            continue
        yield path.relative_to(APP).as_posix(), path.read_text(encoding="utf-8")


def test_a45_only_the_store_builds_a_reference_string():
    builders = [
        name
        for name, text in _modules()
        if name != "ingest/payload_store.py"
        and name not in DISPLAY_ONLY
        and re.search(r"""["']sha256:["']|ref_for\(""", text)
    ]
    assert builders == []


def test_a45_every_module_that_writes_a_reference_takes_it_from_put():
    writers = {name: text for name, text in _modules() if REFERENCE_COLUMNS.search(text)}
    assert set(writers) >= {"ingest/capture.py", "explain/evidence.py", "explain/pipeline.py"}
    assert [name for name, text in writers.items() if ".put(" not in text] == []
