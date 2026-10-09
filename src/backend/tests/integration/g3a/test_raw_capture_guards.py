"""A rejection test per in-scope integrity path (B-1), at revision 0004.

Each test carries `@pytest.mark.path("<id>", "rejection")`, which the meta-tests read: a path
registered without a rejection test, or a test naming a path that is not registered, fails
the build. Path ids are those of docs/testing/WAVE-01-ACCEPTANCE.md section 4.
"""

import psycopg
import pytest

from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", "BR-04", "PROC-05", level="covered"),
]

APPEND_ONLY = psycopg.errors.RestrictViolation
NOT_ADMISSIBLE = psycopg.errors.ObjectNotInPrerequisiteState


@pytest.fixture(scope="module")
def url(database_at) -> str:
    return database_at("0004_integrity_guards")


@pytest.fixture
def conn(url):
    with connect(url, autocommit=True) as c:
        yield c


@pytest.fixture
def provider(conn):
    return rows.new_provider(conn)


def _sealed_with_capture(conn, provider):
    """A sealed session holding an attempt, an ok result and its response."""
    sid = rows.new_session(conn, "active")
    aid = rows.full_ok_capture(conn, sid, provider)
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    rows.advance(conn, sid, "sealed")
    return sid, aid


# --- 11, 12, 14, 15c: append-only, always ---------------------------------------------------------

UPDATES = {
    "poll_attempts": "UPDATE poll_attempts SET requested_at = now() WHERE id = %(aid)s",
    "poll_attempt_results": "UPDATE poll_attempt_results SET completed_at = now() WHERE attempt_id = %(aid)s",
    "poll_responses": "UPDATE poll_responses SET received_at = now() WHERE attempt_id = %(aid)s",
}
DELETES = {
    "poll_attempts": "DELETE FROM poll_attempts WHERE id = %(aid)s",
    "poll_attempt_results": "DELETE FROM poll_attempt_results WHERE attempt_id = %(aid)s",
    "poll_responses": "DELETE FROM poll_responses WHERE attempt_id = %(aid)s",
}
PATH_OF_TABLE = {"poll_attempts": "14", "poll_attempt_results": "15c", "poll_responses": "12"}


@pytest.mark.path("11", "rejection")
@pytest.mark.parametrize("table", UPDATES)
@pytest.mark.parametrize("op", ["update", "delete"])
def test_path_11_raw_captures_of_a_non_active_session_cannot_be_changed(conn, provider, table, op):
    _, aid = _sealed_with_capture(conn, provider)
    sql = (UPDATES if op == "update" else DELETES)[table]
    with pytest.raises(APPEND_ONLY, match="append-only"):
        conn.execute(sql, {"aid": aid})


@pytest.mark.path("12", "rejection")
@pytest.mark.parametrize("state", ["active", "closing", "draining", "sealed"])
@pytest.mark.parametrize("op", ["update", "delete"])
def test_path_12_poll_responses_are_append_only_in_every_state(conn, provider, state, op):
    sid = rows.new_session(conn, "active")
    aid = rows.full_ok_capture(conn, sid, provider)
    for step in rows.PATH[state][2:]:
        rows.advance(conn, sid, step)
    sql = (UPDATES if op == "update" else DELETES)["poll_responses"]
    with pytest.raises(APPEND_ONLY, match="poll_responses is append-only"):
        conn.execute(sql, {"aid": aid})


@pytest.mark.path("14", "rejection")
@pytest.mark.parametrize("op", ["update", "delete"])
def test_path_14_poll_attempts_are_append_only_even_while_active(conn, provider, op):
    sid = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    sql = (UPDATES if op == "update" else DELETES)["poll_attempts"]
    with pytest.raises(APPEND_ONLY, match="poll_attempts is append-only"):
        conn.execute(sql, {"aid": aid})


@pytest.mark.path("15c", "rejection")
@pytest.mark.parametrize("op", ["update", "delete"])
def test_path_15c_poll_attempt_results_are_append_only(conn, provider, op):
    sid = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    rows.new_result(conn, aid, sid, "timeout")
    sql = (UPDATES if op == "update" else DELETES)["poll_attempt_results"]
    with pytest.raises(APPEND_ONLY, match="poll_attempt_results is append-only"):
        conn.execute(sql, {"aid": aid})


def test_no_result_can_be_rewritten_from_failure_to_success(conn, provider):
    """The reason the layer is append-only: is_ok, the target of the response key, cannot flip."""
    sid = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    rows.new_result(conn, aid, sid, "rate_limited")
    with pytest.raises(APPEND_ONLY):
        conn.execute(
            "UPDATE poll_attempt_results SET outcome='ok', http_status=200, error_class=NULL "
            "WHERE attempt_id=%s",
            (aid,),
        )


# --- 13, 15, 15b: the session-state locks, by state (B-4) -------------------------------------------

ATTEMPT_STATES = ["planned", "closing", "draining", "sealed", "failed"]


@pytest.mark.path("15", "rejection")
@pytest.mark.parametrize("state", ATTEMPT_STATES)
def test_path_15_an_attempt_is_refused_outside_active(conn, provider, state):
    sid = rows.new_session(conn, state)
    with pytest.raises(NOT_ADMISSIBLE, match=f"is {state}: new attempts are not accepted"):
        rows.new_attempt(conn, sid, provider)


@pytest.mark.path("15", "rejection")
def test_path_15_an_attempt_is_accepted_while_active(conn, provider):
    assert rows.new_attempt(conn, rows.new_session(conn, "active"), provider) > 0


@pytest.mark.path("15", "rejection")
def test_path_15_an_attempt_for_a_missing_session_is_refused(conn, provider):
    with pytest.raises(NOT_ADMISSIBLE, match="does not exist"):
        rows.new_attempt(conn, 987654321, provider)


def _attempt_then_move(conn, provider, target):
    """An attempt made while active, then the session moves on to `target`."""
    sid = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    for step in rows.PATH[target][2:]:
        rows.advance(conn, sid, step)
    return sid, aid


@pytest.mark.path("15b", "rejection")
@pytest.mark.parametrize("target", ["active", "closing", "draining"])
@pytest.mark.parametrize("outcome", ["ok", "timeout", "http_error", "rate_limited"])
def test_path_15b_a_result_is_admitted_through_drain(conn, provider, target, outcome):
    """Finishing accepted work: a legitimate result arriving during closing or draining."""
    sid, aid = _attempt_then_move(conn, provider, target)
    rows.new_result(conn, aid, sid, outcome)


@pytest.mark.path("15b", "rejection")
@pytest.mark.parametrize("target", ["sealed", "failed"])
def test_path_15b_a_result_is_refused_after_seal_or_failure(conn, provider, target):
    sid, aid = _attempt_then_move(conn, provider, target)
    with pytest.raises(NOT_ADMISSIBLE, match=f"is {target}: captures are closed"):
        rows.new_result(conn, aid, sid, "timeout")


@pytest.mark.path("15b", "rejection")
def test_path_15b_a_result_in_a_planned_session_is_refused(conn):
    sid = rows.new_session(conn, "planned")
    with pytest.raises(NOT_ADMISSIBLE, match="is planned: captures are closed"):
        rows.new_result(conn, 1, sid, "timeout")


@pytest.mark.path("13", "rejection")
@pytest.mark.parametrize("target", ["active", "closing", "draining"])
def test_path_13_a_response_is_admitted_through_drain(conn, provider, target):
    sid = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    rows.new_result(conn, aid, sid, "ok")
    for step in rows.PATH[target][2:]:
        rows.advance(conn, sid, step)
    assert rows.new_response(conn, aid, sid) > 0


@pytest.mark.path("13", "rejection")
def test_path_13_a_response_is_refused_after_the_session_failed(conn, provider):
    sid = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    rows.new_result(conn, aid, sid, "ok")
    rows.advance(conn, sid, "failed")
    with pytest.raises(NOT_ADMISSIBLE, match="is failed: captures are closed"):
        rows.new_response(conn, aid, sid)


@pytest.mark.path("13", "rejection")
def test_path_13_a_response_is_refused_after_seal(conn, provider):
    sid, aid = _sealed_with_capture(conn, provider)
    with pytest.raises(NOT_ADMISSIBLE, match="is sealed: captures are closed"):
        rows.new_response(conn, aid, sid)


# --- 15d, 15e, 15g: keys and CHECKs, exercised through the real table with the guards on --------------


@pytest.mark.path("15d", "rejection")
def test_path_15d_a_result_for_another_sessions_attempt_is_refused(conn, provider):
    sid, other = rows.new_session(conn, "active"), rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        rows.new_result(conn, aid, other, "ok")


@pytest.mark.path("15d", "rejection")
def test_path_15d_a_response_for_another_sessions_attempt_is_refused(conn, provider):
    sid, other = rows.new_session(conn, "active"), rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    rows.new_result(conn, aid, sid, "ok")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        rows.new_response(conn, aid, other)


@pytest.mark.path("15e", "rejection")
@pytest.mark.parametrize("outcome", ["timeout", "http_error", "rate_limited"])
def test_path_15e_a_response_for_a_result_that_did_not_succeed_is_refused(conn, provider, outcome):
    sid = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    rows.new_result(conn, aid, sid, outcome)
    with pytest.raises(psycopg.errors.ForeignKeyViolation, match="is_ok"):
        rows.new_response(conn, aid, sid)


@pytest.mark.path("15g", "rejection")
@pytest.mark.parametrize(
    ("outcome", "override"),
    [
        ("timeout", {"http_status": 504}),
        ("ok", {"http_status": None}),
        ("http_error", {"http_status": None}),
        ("rate_limited", {"http_status": None}),
        ("ok", {"error_class": "oops"}),
    ],
)
def test_path_15g_a_status_contradicting_the_outcome_is_refused(conn, provider, outcome, override):
    sid = rows.new_session(conn, "active")
    aid = rows.new_attempt(conn, sid, provider)
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.new_result(conn, aid, sid, outcome, **override)


# --- 15f: the sealing entry precondition --------------------------------------------------------------


@pytest.mark.path("15f", "rejection")
def test_path_15f_a_session_with_an_ok_result_and_no_response_cannot_seal(conn, provider):
    sid = rows.new_session(conn, "active")
    rows.new_result(conn, rows.new_attempt(conn, sid, provider), sid, "ok")
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    with pytest.raises(NOT_ADMISSIBLE, match="cannot seal"):
        rows.advance(conn, sid, "sealed")


# --- 20: repointing a payload reference ----------------------------------------------------------------


@pytest.mark.path("20", "rejection")
def test_path_20_payload_ref_and_digest_cannot_be_repointed(conn, provider):
    sid = rows.new_session(conn, "active")
    aid = rows.full_ok_capture(conn, sid, provider)
    other = rows.sha(b"different bytes")
    with pytest.raises(APPEND_ONLY, match="append-only"):
        conn.execute(
            "UPDATE poll_responses SET payload_ref=%s, body_sha256=%s WHERE attempt_id=%s",
            (rows.ref_of(other), other, aid),
        )
    # And, were the trigger ever absent, the agreement CHECK still refuses a one-sided repoint.
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.new_response(
            conn,
            rows.new_attempt(conn, sid, provider),
            sid,
            payload_ref=rows.ref_of(other),
        )


# --- 22b: provider slug ------------------------------------------------------------------------------------


@pytest.mark.path("22b", "rejection")
def test_path_22b_a_provider_slug_is_immutable(conn, provider):
    with pytest.raises(APPEND_ONLY, match="slug is immutable"):
        conn.execute("UPDATE providers SET slug = 'renamed' WHERE id = %s", (provider,))
    # Other columns may change: only the slug is the stable key.
    conn.execute(
        "UPDATE providers SET display_name = 'Renamed Provider' WHERE id = %s", (provider,)
    )
