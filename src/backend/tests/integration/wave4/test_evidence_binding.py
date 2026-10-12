"""BR-07 made structural: evidence, frozen snapshots, the binding, explanations and citations.

WAVE-04-ACCEPTANCE §4.2, §4.2a, §5; paths 75, 77, 82, 83, 93–95, 161–170, 175–180, 190–192;
criteria A-2, A-4, A-12, A-15–A-17, A-33, A-35, A-38, A-39, A-42.
"""

from __future__ import annotations

import json

import psycopg
import pytest

from tests.support import explain as x
from tests.support.race import Worker, wait_until_blocked

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("IN-05", "BR-07", level="foundation"),
]

CHECK, FK, UNIQUE = (
    psycopg.errors.CheckViolation,
    psycopg.errors.ForeignKeyViolation,
    psycopg.errors.UniqueViolation,
)
STATE = psycopg.errors.ObjectNotInPrerequisiteState
APPEND = psycopg.errors.RestrictViolation
AT_COMMIT = psycopg.errors.IntegrityConstraintViolation
DENIED = psycopg.errors.InsufficientPrivilege
BIND = "SELECT bind_job_evidence(%s, %s, %s)"


@pytest.fixture
def conn(fresh_db):
    with psycopg.connect(fresh_db, autocommit=True) as c:
        x.money_world(c)
        yield c


def _done(conn, items: int = 2) -> dict:
    built = x.running_job(conn, items=items)
    built["attempt"] = x.ok_attempt(conn, built["job"], x.PRICE_REF)
    return built


# --- evidence items and their availability ----------------------------------------------------------


@pytest.mark.path("164", "rejection")
def test_a12_availability_is_the_later_of_publication_and_first_sight(conn):
    cases = [
        (x.BEFORE, "2026-10-09T09:00Z", "2026-10-09 10:00:00+00"),  # observed later
        ("2026-10-09T09:00Z", x.BEFORE, "2026-10-09 10:00:00+00"),  # published later
        (x.BEFORE, None, "2026-10-09 10:00:00+00"),  # no publication time
    ]
    for observed, published, expected in cases:
        item, _ = x.evidence_item(conn, observed=observed, published=published)
        assert conn.execute(
            "SELECT available_at::text FROM evidence_items WHERE id = %s", (item,)
        ).fetchone() == (expected,)
    x.refuses(
        conn, APPEND, "append-only", "UPDATE evidence_items SET title = 'x' WHERE id = %s", (item,)
    )
    x.refuses(conn, APPEND, "append-only", "DELETE FROM evidence_items WHERE id = %s", (item,))
    assert x.count(conn, "evidence_items") == 3


# --- snapshots: membership, count and the freeze -------------------------------------------------------


@pytest.mark.path("190", "rejection")
@pytest.mark.path("191", "rejection")
@pytest.mark.path("192", "rejection")
def test_a42_item_count_is_reconciled_at_commit_from_both_sides(conn):
    a, b, c = (x.evidence_item(conn)[0] for _ in range(3))
    with pytest.raises(AT_COMMIT, match="declares 2 items but 1 rows exist"), conn.transaction():
        sid = conn.execute(
            "INSERT INTO evidence_snapshots (cutoff_at, built_at, item_count, query_ref) "
            "VALUES (%s, now(), 2, 'q') RETURNING id",
            (x.CUTOFF,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO evidence_snapshot_items SELECT %s, id, %s, available_at FROM evidence_items "
            "WHERE id = %s",
            (sid, x.CUTOFF, a),
        )
    snap = x.snapshot(conn, [a, b])
    add = (
        "INSERT INTO evidence_snapshot_items SELECT %s, id, %s, available_at FROM evidence_items "
        "WHERE id = %s"
    )
    with pytest.raises(AT_COMMIT, match="declares 2 items but 3 rows exist"), conn.transaction():
        conn.execute(add, (snap, x.CUTOFF, c))
    with pytest.raises(AT_COMMIT, match="declares 5 items"), conn.transaction():
        conn.execute("UPDATE evidence_snapshots SET item_count = 5 WHERE id = %s", (snap,))
    with pytest.raises(AT_COMMIT, match="declares 2 items but 1 rows exist"), conn.transaction():
        conn.execute(
            "DELETE FROM evidence_snapshot_items WHERE snapshot_id = %s AND evidence_item_id = %s",
            (snap, b),
        )
    with conn.transaction():
        conn.execute(add, (snap, x.CUTOFF, c))
        conn.execute("UPDATE evidence_snapshots SET item_count = 3 WHERE id = %s", (snap,))
    assert x.count(conn, "evidence_snapshot_items", "snapshot_id = %s", (snap,)) == 3


@pytest.mark.path("82", "rejection")
@pytest.mark.path("83", "rejection")
def test_a15_a_bound_snapshot_is_frozen(conn):
    built = x.bound_job(conn)
    snap = built["snapshot"]
    x.refuses(
        conn,
        STATE,
        "bound and immutable",
        "UPDATE evidence_snapshots SET query_ref = 'x' WHERE id = %s",
        (snap,),
    )
    x.refuses(
        conn, APPEND, "may not be deleted", "DELETE FROM evidence_snapshots WHERE id = %s", (snap,)
    )
    extra = x.evidence_item(conn)[0]
    x.refuses(
        conn,
        STATE,
        "items are frozen",
        "INSERT INTO evidence_snapshot_items SELECT %s, id, %s, available_at FROM evidence_items "
        "WHERE id = %s",
        (snap, x.CUTOFF, extra),
    )
    x.refuses(
        conn,
        STATE,
        "items are frozen",
        "DELETE FROM evidence_snapshot_items WHERE snapshot_id = %s",
        (snap,),
    )
    conn.execute(
        "UPDATE evidence_snapshots SET bound_at = bound_at WHERE id = %s", (snap,)
    )  # no-op
    assert x.count(conn, "evidence_snapshot_items", "snapshot_id = %s", (snap,)) == 2


# --- the binding --------------------------------------------------------------------------------------


@pytest.mark.path("93", "rejection")
@pytest.mark.path("163", "rejection")
def test_a16_the_bound_snapshot_carries_the_jobs_cutoff(conn):
    job = x.live_job(conn)
    other = x.snapshot(conn, [x.evidence_item(conn)[0]], cutoff="2026-10-09T11:00Z")
    # freeze `other` by binding it to a job of its own cutoff, so only the cutoff key can refuse below
    conn.execute(BIND, (x.live_job(conn, cutoff="2026-10-09T11:00Z"), other, x.packet(conn)))
    pkt = x.packet(conn)
    x.refuses(conn, STATE, "snapshot cutoff", BIND, (job, other, pkt))
    x.refuses(
        conn,
        FK,
        "explanation_job_evidence_evidence_snapshot_id_cutoff_at_fkey",
        "INSERT INTO explanation_job_evidence (job_id, evidence_snapshot_id, cutoff_at, bound_at, "
        "packet_sha256) VALUES (%s, %s, %s, now(), %s)",
        (job, other, x.CUTOFF, pkt),
    )
    good = x.snapshot(conn, [x.evidence_item(conn)[0]])
    conn.execute(BIND, (job, good, pkt))
    assert conn.execute(
        "SELECT s.is_bound, e.evidence_snapshot_id FROM explanation_job_evidence e "
        "JOIN evidence_snapshots s ON s.id = e.evidence_snapshot_id WHERE e.job_id = %s",
        (job,),
    ).fetchone() == (True, good)
    assert x.count(conn, "explanation_job_evidence") == 2


@pytest.mark.path("94", "rejection")
@pytest.mark.path("176", "rejection")
@pytest.mark.path("161", "rejection")
def test_a38_one_binding_per_job_and_it_is_append_only(conn):
    built = x.bound_job(conn)
    job = built["job"]
    snap = x.snapshot(conn, [x.evidence_item(conn)[0]])
    x.refuses(conn, STATE, "already bound", BIND, (job, snap, x.packet(conn)))
    x.refuses(
        conn,
        UNIQUE,
        "explanation_job_evidence_pkey",
        "INSERT INTO explanation_job_evidence (job_id, evidence_snapshot_id, cutoff_at, bound_at, "
        "packet_sha256) VALUES (%s, %s, %s, now(), %s)",
        (job, built["snapshot"], x.CUTOFF, built["packet"]),
    )
    x.refuses(
        conn,
        APPEND,
        "append-only",
        "UPDATE explanation_job_evidence SET bound_at = now() WHERE job_id = %s",
        (job,),
    )
    x.refuses(
        conn,
        APPEND,
        "append-only",
        "DELETE FROM explanation_job_evidence WHERE job_id = %s",
        (job,),
    )
    assert x.count(conn, "explanation_job_evidence", "job_id = %s", (job,)) == 1


@pytest.mark.path("162", "rejection")
def test_a_binding_names_only_a_frozen_snapshot(conn):
    job = x.live_job(conn)
    open_snap = x.snapshot(conn, [x.evidence_item(conn)[0]])
    x.refuses(
        conn,
        FK,
        "explanation_job_evidence_evidence_snapshot_id_is_bound_fkey",
        "INSERT INTO explanation_job_evidence (job_id, evidence_snapshot_id, cutoff_at, bound_at, "
        "packet_sha256) VALUES (%s, %s, %s, now(), %s)",
        (job, open_snap, x.CUTOFF, x.packet(conn)),
    )
    conn.execute(BIND, (job, open_snap, x.packet(conn)))
    assert x.count(conn, "explanation_job_evidence", "job_id = %s", (job,)) == 1


@pytest.mark.path("175", "rejection")
def test_evidence_binds_only_to_a_queued_job(conn):
    for to in ("running", "failed"):
        job = x.live_job(conn)
        x.transition(conn, job, "running")
        if to == "failed":
            x.transition(conn, job, "failed")
        snap = x.snapshot(conn, [x.evidence_item(conn)[0]])
        x.refuses(conn, STATE, f"is {to}, not queued", BIND, (job, snap, x.packet(conn)))
    assert x.count(conn, "explanation_job_evidence") == 0
    x.bound_job(conn)
    assert x.count(conn, "explanation_job_evidence") == 1


def test_a_packet_built_for_other_references_is_not_this_jobs_packet(conn):
    job = x.live_job(conn)
    snap = x.snapshot(conn, [x.evidence_item(conn)[0]])
    x.refuses(
        conn,
        STATE,
        "packet references differ",
        BIND,
        (job, snap, x.packet(conn, refs={"prompt_ref": "prompt-v2"})),
    )
    conn.execute(BIND, (job, snap, x.packet(conn)))
    assert x.count(conn, "explanation_job_evidence", "job_id = %s", (job,)) == 1


@pytest.mark.req("VAL-05", level="foundation")
def test_a7_nothing_is_attempted_before_binding(conn):
    job = x.live_job(conn)
    x.transition(conn, job, "running")
    x.refuses(
        conn,
        STATE,
        "no bound evidence",
        "SELECT begin_attempt(%s, NULL, 'a', 'd', %s, %s, 4096, 256, '5 minutes')",
        (job, x.sha(b"r"), x.PRICE_REF),
    )
    assert x.count(conn, "explanation_attempts", "job_id = %s", (job,)) == 0


# --- explanations ----------------------------------------------------------------------------------------


def _direct_explanation(
    conn, job, attempt, snapshot, *, classification="unresolved", confidence=None, count=0
):
    conn.execute(
        "INSERT INTO explanations (job_id, is_done, attempt_no, is_ok, classification, confidence, "
        "narrative, evidence_snapshot_id, citation_count, committed_at) "
        "VALUES (%s, true, %s, true, %s, %s, 'n', %s, %s, now())",
        (job, attempt, classification, confidence, snapshot, count),
    )


@pytest.mark.path("75", "rejection")
@pytest.mark.req("FR-16", "VAL-03", level="foundation")
def test_a2_no_explanation_for_a_job_that_is_not_done(conn):
    for state in ("queued", "running", "failed", "deferred"):
        built = x.bound_job(conn)
        job = built["job"]
        if state != "queued":
            if state == "deferred":
                x.transition(conn, job, "deferred", "budget_exhausted")
            else:
                x.transition(conn, job, "running")
                if state == "failed":
                    x.transition(conn, job, "failed")
        with pytest.raises(FK, match="explanations_job_id_is_done_fkey"), conn.transaction():
            _direct_explanation(conn, job, 1, built["snapshot"])
    built = _done(conn)
    x.commit(conn, built["job"], built["attempt"], citations=built["items"][:1])
    assert x.count(conn, "explanations") == 1


@pytest.mark.path("77", "rejection")
@pytest.mark.path("170", "rejection")
@pytest.mark.req("VAL-05", level="foundation")
def test_a4_unresolved_has_no_confidence_and_a_supported_category_cites(conn):
    built = _done(conn)
    job, attempt, items = built["job"], built["attempt"], built["items"]
    commit = "SELECT commit_explanation(%s, NULL, %s, %s, %s, 'n', %s::jsonb)"
    cite = json.dumps([{"evidence_item_id": items[0], "quoted_span": None}])
    x.refuses(
        conn,
        CHECK,
        "explanations_unresolved_has_no_confidence",
        commit,
        (job, attempt, "unresolved", "0.5", "[]"),
    )
    x.refuses(
        conn,
        CHECK,
        "explanations_unresolved_has_no_confidence",
        commit,
        (job, attempt, "stale_pricing", None, cite),
    )
    x.refuses(
        conn,
        CHECK,
        "explanations_supported_cites_evidence",
        commit,
        (job, attempt, "stale_pricing", "0.7", "[]"),
    )
    x.commit(conn, job, attempt, classification="unresolved", confidence=None)
    assert conn.execute(
        "SELECT classification, confidence, citation_count FROM explanations WHERE job_id = %s",
        (job,),
    ).fetchone() == ("unresolved", None, 0)


@pytest.mark.path("95", "rejection")
def test_a17_an_explanation_cites_the_bound_snapshot(conn):
    built = _done(conn)
    job = built["job"]
    other = x.snapshot(conn, [x.evidence_item(conn)[0]])
    with (
        pytest.raises(FK, match="explanations_job_id_evidence_snapshot_id_fkey"),
        conn.transaction(),
    ):
        conn.execute(
            "UPDATE explanation_jobs SET state = 'done', settled_at = now() WHERE id = %s", (job,)
        )
        _direct_explanation(conn, job, built["attempt"], other)
    x.commit(conn, job, built["attempt"], citations=built["items"][:1])
    assert conn.execute(
        "SELECT evidence_snapshot_id FROM explanations WHERE job_id = %s", (job,)
    ).fetchone() == (built["snapshot"],)


# --- citations ------------------------------------------------------------------------------------------


CITE = (
    "INSERT INTO explanation_evidence (job_id, evidence_snapshot_id, evidence_item_id, available_at, "
    "cutoff_at, cited_ordinal) VALUES (%s, %s, %s, %s, %s, %s)"
)


def _available(conn, item):
    return conn.execute(
        "SELECT available_at FROM evidence_items WHERE id = %s", (item,)
    ).fetchone()[0]


@pytest.mark.path("165", "rejection")
@pytest.mark.path("179", "rejection")
@pytest.mark.req("REP-03", level="foundation")
def test_a33_a_citation_belongs_to_a_committed_explanation_and_its_snapshot(conn):
    built = _done(conn)
    job, item = built["job"], built["items"][0]
    x.refuses(
        conn,
        FK,
        "explanation_evidence_job_id_evidence_snapshot_id_fkey",
        CITE,
        (job, built["snapshot"], item, _available(conn, item), x.CUTOFF, 1),
    )
    x.commit(conn, job, built["attempt"], citations=[item])
    foreign = x.evidence_item(conn)[0]
    other = x.snapshot(conn, [foreign])
    x.refuses(
        conn,
        FK,
        "explanation_evidence_job_id_evidence_snapshot_id_fkey",
        CITE,
        (job, other, foreign, _available(conn, foreign), x.CUTOFF, 2),
    )
    rows = conn.execute(
        "SELECT e.cited_ordinal, i.source_id, i.source_ref, i.available_at FROM explanation_evidence e "
        "JOIN evidence_items i ON i.id = e.evidence_item_id WHERE e.job_id = %s ORDER BY cited_ordinal",
        (job,),
    ).fetchall()
    assert [r[0] for r in rows] == [1] and rows[0][1] == "fixture"


@pytest.mark.path("166", "rejection")
def test_a_citation_names_an_item_in_the_snapshot(conn):
    built = _done(conn)
    outsider = x.evidence_item(conn)[0]
    x.refuses(
        conn,
        FK,
        "explanation_evidence_evidence_snapshot_id_evidence_item_id_fkey",
        "SELECT commit_explanation(%s, NULL, %s, 'stale_pricing', 0.7, 'n', %s::jsonb)",
        (
            built["job"],
            built["attempt"],
            json.dumps([{"evidence_item_id": outsider, "quoted_span": None}]),
        ),
    )
    x.commit(conn, built["job"], built["attempt"], citations=built["items"])
    assert x.count(conn, "explanation_evidence", "job_id = %s", (built["job"],)) == 2


@pytest.mark.path("167", "rejection")
@pytest.mark.path("169", "rejection")
@pytest.mark.path("177", "rejection")
@pytest.mark.path("178", "rejection")
def test_a39_citations_cannot_misstate_or_drift_from_the_declared_count(conn):
    built = _done(conn, items=3)
    job, snap, items = built["job"], built["snapshot"], built["items"]
    done = "UPDATE explanation_jobs SET state = 'done', settled_at = now() WHERE id = %s"

    def attempt(count, cites):
        with conn.transaction():
            conn.execute(done, (job,))
            _direct_explanation(
                conn,
                job,
                built["attempt"],
                snap,
                classification="stale_pricing",
                confidence="0.6",
                count=count,
            )
            for item, ordinal, available, cutoff in cites:
                conn.execute(CITE, (job, snap, item, available, cutoff, ordinal))

    a0, a1 = _available(conn, items[0]), _available(conn, items[1])
    with pytest.raises(FK, match="explanation_evidence_evidence_item_id_available_at_fkey"):
        attempt(1, [(items[0], 1, x.BEFORE.replace("10:00", "09:00"), x.CUTOFF)])
    with pytest.raises(CHECK, match="explanation_evidence_within_cutoff"):
        attempt(1, [(items[0], 1, a0, "2026-10-09T08:00Z")])
    with pytest.raises(AT_COMMIT, match="declares 2 citations but 1 rows exist"):
        attempt(2, [(items[0], 1, a0, x.CUTOFF)])
    with pytest.raises(AT_COMMIT, match="ordinals are not 1..2"):
        attempt(2, [(items[0], 1, a0, x.CUTOFF), (items[1], 3, a1, x.CUTOFF)])
    x.commit(conn, job, built["attempt"], citations=items[:2])
    with (
        pytest.raises(AT_COMMIT, match="declares 2 citations but 3 rows exist"),
        conn.transaction(),
    ):
        conn.execute(CITE, (job, snap, items[2], _available(conn, items[2]), x.CUTOFF, 3))
    assert conn.execute(
        "SELECT citation_count FROM explanations WHERE job_id = %s", (job,)
    ).fetchone() == (2,)


@pytest.mark.path("168", "rejection")
@pytest.mark.path("180", "rejection")
def test_citations_are_append_only_and_written_only_by_the_procedure(conn):
    built = _done(conn)
    job = built["job"]
    x.commit(conn, job, built["attempt"], citations=built["items"][:1])
    x.refuses(
        conn,
        APPEND,
        "append-only",
        "UPDATE explanation_evidence SET quoted_span = 'x' WHERE job_id = %s",
        (job,),
    )
    x.refuses(
        conn, APPEND, "append-only", "DELETE FROM explanation_evidence WHERE job_id = %s", (job,)
    )
    for role in ("edgewise_app", "edgewise_worker"):
        conn.execute(f"SET ROLE {role}")
        try:
            for sql in (
                "INSERT INTO explanations (job_id) VALUES (1)",
                "INSERT INTO explanation_evidence (job_id) VALUES (1)",
                "UPDATE explanation_evidence SET quoted_span = 'x'",
                "DELETE FROM explanations",
            ):
                x.refuses(conn, DENIED, "permission denied", sql)
            assert x.count(conn, "explanation_evidence", "job_id = %s", (job,)) == 1  # SELECT works
        finally:
            conn.execute("RESET ROLE")


# --- races: the binding against concurrent writers ----------------------------------------------------------


@pytest.mark.path("82", "race")
@pytest.mark.path("83", "race")
@pytest.mark.path("163", "race")
def test_race_a_snapshot_write_waiting_on_a_binding_is_refused_once_bound(fresh_db):
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        x.money_world(conn)
        job = x.live_job(conn)
        item = x.evidence_item(conn)[0]
        snap = x.snapshot(conn, [x.evidence_item(conn)[0]])
        pkt = x.packet(conn)
    bind = Worker(fresh_db, BIND, (job, snap, pkt)).run_now()
    assert bind.error is None
    add = Worker(
        fresh_db,
        "INSERT INTO evidence_snapshot_items SELECT %s, id, %s, available_at FROM evidence_items "
        "WHERE id = %s",
        (snap, x.CUTOFF, item),
    ).start()
    rewrite = Worker(
        fresh_db, "UPDATE evidence_snapshots SET query_ref = 'x' WHERE id = %s", (snap,)
    ).start()
    wait_until_blocked(fresh_db, add.pid)
    wait_until_blocked(fresh_db, rewrite.pid)
    bind.commit()
    for w in (add, rewrite):
        w.join()
        w.rollback()
        w.close()
    bind.close()
    assert isinstance(add.error, STATE) and "items are frozen" in str(add.error)
    assert isinstance(rewrite.error, STATE) and "bound and immutable" in str(rewrite.error)
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        assert x.count(conn, "evidence_snapshot_items", "snapshot_id = %s", (snap,)) == 1


@pytest.mark.path("175", "race")
@pytest.mark.path("176", "race")
def test_race_a_binding_waiting_on_the_job_lock_sees_its_state(fresh_db):
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        x.money_world(conn)
        job = x.live_job(conn)
        snaps = [x.snapshot(conn, [x.evidence_item(conn)[0]]) for _ in range(2)]
        pkts = [x.packet(conn) for _ in range(2)]
        moved = x.live_job(conn)
        moved_snap = x.snapshot(conn, [x.evidence_item(conn)[0]])
    first = Worker(fresh_db, BIND, (job, snaps[0], pkts[0])).run_now()
    second = Worker(fresh_db, BIND, (job, snaps[1], pkts[1])).start()
    start = Worker(
        fresh_db, "SELECT transition_explanation_job(%s, NULL, 'running', NULL)", (moved,)
    ).run_now()
    wait_until_blocked(fresh_db, second.pid)
    first.commit()
    second.join()
    second.rollback()
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        late_pkt = x.packet(conn)
    late = Worker(fresh_db, BIND, (moved, moved_snap, late_pkt)).start()
    wait_until_blocked(fresh_db, late.pid)
    start.commit()
    late.join()
    late.rollback()
    for w in (first, second, start, late):
        w.close()
    assert isinstance(second.error, STATE) and "already bound" in str(second.error)
    assert isinstance(late.error, STATE) and "is running, not queued" in str(late.error)
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        assert x.count(conn, "explanation_job_evidence") == 1
