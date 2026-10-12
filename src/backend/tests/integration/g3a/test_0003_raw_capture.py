"""Revision 0003: providers and the three raw-capture relations, asserted at that revision.

Everything here is enforced by keys and CHECKs. No trigger exists yet (0004), so these tests
cannot pass because of a trigger: they prove the shape does the work it claims.
"""

import psycopg
import pytest

from tests.support import rows
from tests.support.db import connect, run_alembic, tables

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", "BR-04", level="foundation"),
]

RAW = {"providers", "poll_attempts", "poll_attempt_results", "poll_responses"}


@pytest.fixture(scope="module")
def url(database_at) -> str:
    return database_at("0003_raw_capture")


@pytest.fixture
def conn(url):
    with connect(url, autocommit=True) as c:
        yield c


@pytest.fixture
def session_and_provider(conn):
    return rows.new_session(conn, "active"), rows.new_provider(conn)


def test_schema_at_this_revision(url):
    assert tables(url) == {"alembic_version", "collection_sessions", *RAW}


def test_providers_are_created_empty(database_at):
    # Seeding is a change-controlled 0006; this revision must not carry provider rows.
    with connect(database_at("0003_raw_capture"), autocommit=True) as c:
        assert c.execute("SELECT count(*) FROM providers").fetchone()[0] == 0


def test_round_trip_twice(database_at):
    url = database_at("0002_collection_sessions")
    for _ in range(2):
        run_alembic(url, "upgrade", "0003_raw_capture")
        assert RAW <= tables(url)
        run_alembic(url, "downgrade", "0002_collection_sessions")
        assert not (RAW & tables(url))


def test_provider_slug_is_unique(conn):
    rows.new_provider(conn)
    slug = conn.execute("SELECT slug FROM providers LIMIT 1").fetchone()[0]
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO providers (slug, display_name, domain) VALUES (%s, 'x', 'y')", (slug,)
        )


# --- B-4 (shape): one result per attempt ---------------------------------------------------


def test_no_second_result_for_one_attempt(conn, session_and_provider):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "timeout")
    with pytest.raises(psycopg.errors.UniqueViolation):
        rows.new_result(conn, aid, sid, "timeout")


# --- B-5: a response needs an ok result in the same session (paths 15d, 15e) -----------------


def test_response_accepted_for_an_ok_result(conn, session_and_provider):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "ok")
    assert rows.new_response(conn, aid, sid) > 0


@pytest.mark.parametrize("outcome", ["timeout", "http_error", "rate_limited"])
def test_response_refused_when_the_result_is_not_ok(conn, session_and_provider, outcome):
    """The composite key is what enforces this: a CHECK cannot see the other table's outcome."""
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, outcome)
    with pytest.raises(psycopg.errors.ForeignKeyViolation, match="is_ok"):
        rows.new_response(conn, aid, sid)


def test_response_refused_without_any_result(conn, session_and_provider):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        rows.new_response(conn, aid, sid)


def test_response_cannot_claim_a_failed_outcome(conn, session_and_provider):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "timeout")
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.new_response(conn, aid, sid, is_ok=False)


def test_result_for_an_attempt_of_another_session_is_refused(conn, session_and_provider):
    sid, pid = session_and_provider
    other = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, pid)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        rows.new_result(conn, aid, other, "ok")


def test_response_for_an_attempt_of_another_session_is_refused(conn, session_and_provider):
    sid, pid = session_and_provider
    other = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "ok")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        rows.new_response(conn, aid, other)


# --- B-5c: status and outcome agree ----------------------------------------------------------


@pytest.mark.parametrize(
    ("outcome", "status"), [("ok", 200), ("http_error", 503), ("rate_limited", 429)]
)
def test_non_timeout_outcomes_retain_their_status(conn, session_and_provider, outcome, status):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, outcome)
    got = conn.execute(
        "SELECT http_status FROM poll_attempt_results WHERE attempt_id = %s", (aid,)
    ).fetchone()[0]
    assert got == status


def test_timeout_has_no_status(conn, session_and_provider):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "timeout")
    got = conn.execute(
        "SELECT http_status FROM poll_attempt_results WHERE attempt_id = %s", (aid,)
    ).fetchone()[0]
    assert got is None


CONTRADICTIONS = {
    "timeout carrying a status": ("timeout", {"http_status": 504}),
    "ok without a status": ("ok", {"http_status": None}),
    "http_error without a status": ("http_error", {"http_status": None}),
    "rate_limited without a status": ("rate_limited", {"http_status": None}),
    "status below 100": ("http_error", {"http_status": 99}),
    "status above 599": ("http_error", {"http_status": 600}),
    "ok with an error class": ("ok", {"error_class": "oops"}),
    "failure without an error class": ("http_error", {"error_class": None}),
    # Each of these was accepted while the constraint only required "null exactly when
    # timeout" and a 100..599 range: three statuses that contradict the outcome they sit on.
    "ok with a server error": ("ok", {"http_status": 500}),
    "ok with a client error": ("ok", {"http_status": 404}),
    "ok with a redirect": ("ok", {"http_status": 301}),
    "rate_limited with 200": ("rate_limited", {"http_status": 200}),
    "rate_limited with another 4xx": ("rate_limited", {"http_status": 400}),
    "http_error with 200": ("http_error", {"http_status": 200}),
    "http_error with 429, which is rate_limited": ("http_error", {"http_status": 429}),
    "http_error with a redirect": ("http_error", {"http_status": 302}),
}

AGREEMENTS = {
    "ok at 200": ("ok", {"http_status": 200}),
    "ok at 204": ("ok", {"http_status": 204}),
    "rate_limited at 429": ("rate_limited", {"http_status": 429}),
    "http_error at 400": ("http_error", {"http_status": 400}),
    "http_error at 503": ("http_error", {"http_status": 503}),
    "timeout with no status": ("timeout", {"http_status": None}),
}


@pytest.mark.parametrize(("outcome", "override"), AGREEMENTS.values(), ids=AGREEMENTS.keys())
def test_a_status_agreeing_with_its_outcome_is_accepted(
    conn, session_and_provider, outcome, override
):
    """The tightened constraint must not refuse a legitimate pairing: a check that only ever
    rejects is indistinguishable from one that rejects everything."""
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, outcome, **override)


@pytest.mark.parametrize(
    ("outcome", "override"), CONTRADICTIONS.values(), ids=CONTRADICTIONS.keys()
)
def test_contradicting_status_and_outcome_is_refused(conn, session_and_provider, outcome, override):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.new_result(conn, aid, sid, outcome, **override)


def test_unknown_outcome_is_refused(conn, session_and_provider):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO poll_attempt_results (attempt_id, session_id, outcome, completed_at, "
            "http_status, error_class) VALUES (%s, %s, 'partial', %s, 200, NULL)",
            (aid, sid, rows.T1),
        )


# --- Payload provenance enforced in the schema (Record 3.6; B-13 shape) -----------------------


def _ok(conn, session_and_provider):
    sid, pid = session_and_provider
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "ok")
    return aid, sid


def test_payload_ref_must_agree_with_the_digest(conn, session_and_provider):
    aid, sid = _ok(conn, session_and_provider)
    other = rows.ref_of(rows.sha(b"some other bytes"))
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.new_response(conn, aid, sid, payload_ref=other)


@pytest.mark.parametrize(
    "bad", ["sha256:ABC", "md5:" + "a" * 32, "sha256:" + "A" * 64, "plain", ""]
)
def test_payload_ref_format_is_enforced(conn, session_and_provider, bad):
    aid, sid = _ok(conn, session_and_provider)
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.new_response(conn, aid, sid, payload_ref=bad)


def test_digest_length_is_enforced(conn, session_and_provider):
    aid, sid = _ok(conn, session_and_provider)
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.new_response(conn, aid, sid, body_sha256=b"short")


def test_request_digest_length_is_enforced(conn, session_and_provider):
    sid, pid = session_and_provider
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO poll_attempts (session_id, provider_id, requested_at, request_digest) "
            "VALUES (%s, %s, %s, %s)",
            (sid, pid, rows.T0, b"short"),
        )


def test_one_response_per_attempt(conn, session_and_provider):
    aid, sid = _ok(conn, session_and_provider)
    rows.new_response(conn, aid, sid)
    with pytest.raises(psycopg.errors.UniqueViolation):
        rows.new_response(conn, aid, sid, body=b"a different body")


# --- PROC-05: three distinct timestamps, never collapsed ----------------------------------------


@pytest.mark.req("PROC-05", level="foundation")
def test_requested_completed_and_received_are_three_columns(conn):
    def cols(table):
        return {
            r[0]
            for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = %s", (table,)
            ).fetchall()
        }

    assert "requested_at" in cols("poll_attempts")
    assert "completed_at" in cols("poll_attempt_results")
    assert "received_at" in cols("poll_responses")


# --- B-6: the MON-01 denominator and no_result_at_seal ---------------------------------------


def _counts(conn, sid):
    return conn.execute(
        "SELECT attempts, results, responses, failed_results, no_result_at_seal "
        "FROM session_capture_counts WHERE session_id = %s",
        (sid,),
    ).fetchone()


@pytest.mark.req("MON-01", level="foundation")
def test_counts_distinguish_provider_failures_from_attempts_without_a_result(conn):
    """Crashed or in-flight attempts are reported as no_result_at_seal, never as failures."""
    sid, pid = rows.new_session(conn, "draining"), rows.new_provider(conn)
    rows.full_ok_capture(conn, sid, pid)  # ok + response
    a = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, a, sid, "rate_limited")  # a provider failure
    rows.new_attempt(conn, sid, pid)  # crashed: no result
    rows.new_attempt(conn, sid, pid)  # in flight: no result

    assert _counts(conn, sid) == (4, 2, 1, 1, None)  # not sealed: no_result_at_seal is null

    rows.advance(conn, sid, "sealed")
    assert _counts(conn, sid) == (4, 2, 1, 1, 2)


@pytest.mark.req("MON-01", level="foundation")
def test_zero_attempts_is_zero_not_a_rate(conn):
    sid = rows.new_session(conn, "sealed")
    assert _counts(conn, sid) == (0, 0, 0, 0, 0)


@pytest.mark.req("MON-01", level="foundation")
def test_failed_session_reports_no_result_at_seal_as_null(conn):
    sid, pid = rows.new_session(conn, "active"), rows.new_provider(conn)
    rows.new_attempt(conn, sid, pid)
    rows.advance(conn, sid, "failed")
    assert _counts(conn, sid) == (1, 0, 0, 0, None)
