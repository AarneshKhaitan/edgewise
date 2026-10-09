"""The collection_sessions transition matrix of Record 3.4 (B-3), and the sealing precondition.

Every legal origin is accepted, every illegal one refused, required and forbidden fields are
enforced, timestamps and failure_reason and drain_outcome are write-once, and both terminal
states are immutable. Run at revision 0004, where the transition trigger is the mechanism.
"""

import itertools

import psycopg
import pytest

from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", level="foundation"),
]

STATES = ["planned", "active", "closing", "draining", "sealed", "failed"]
LEGAL = {
    ("planned", "active"),
    ("active", "closing"),
    ("closing", "draining"),
    ("draining", "sealed"),
    ("active", "failed"),
    ("closing", "failed"),
    ("draining", "failed"),
}
# The trigger raises one of these; a CHECK failure here would mean the trigger did not fire first.
REFUSED = (psycopg.errors.ObjectNotInPrerequisiteState, psycopg.errors.RestrictViolation)


@pytest.fixture(scope="module")
def url(database_at) -> str:
    return database_at("0004_integrity_guards")


@pytest.fixture
def conn(url):
    with connect(url, autocommit=True) as c:
        yield c


def _state(conn, sid):
    return conn.execute("SELECT state FROM collection_sessions WHERE id = %s", (sid,)).fetchone()[0]


def _origin(conn, state):
    """A session already in `state` (via its legal path)."""
    return rows.new_session(conn, state)


@pytest.mark.parametrize(("origin", "target"), sorted(LEGAL), ids=lambda v: v)
def test_every_legal_transition_is_accepted(conn, origin, target):
    sid = _origin(conn, origin)
    rows.advance(conn, sid, target)
    assert _state(conn, sid) == target


ILLEGAL = [(a, b) for a, b in itertools.product(STATES, STATES) if a != b and (a, b) not in LEGAL]


@pytest.mark.parametrize(("origin", "target"), ILLEGAL, ids=lambda v: v)
def test_every_illegal_transition_is_refused_by_the_trigger(conn, origin, target):
    sid = _origin(conn, origin)
    with pytest.raises(REFUSED):
        rows.advance(conn, sid, target)
    assert _state(conn, sid) == origin


def test_there_are_exactly_seven_legal_transitions():
    # 6 states -> 30 ordered pairs; 7 legal, so 23 illegal. Guards the test data itself.
    assert len(LEGAL) == 7 and len(ILLEGAL) == 23


def test_planned_never_fails_and_sealed_is_reachable_only_from_draining(conn):
    for origin in STATES:
        if origin != "draining":
            sid = _origin(conn, origin)
            with pytest.raises(REFUSED):
                rows.advance(conn, sid, "sealed")
    sid = _origin(conn, "planned")
    with pytest.raises(REFUSED):
        rows.advance(conn, sid, "failed")


@pytest.mark.parametrize("state", [s for s in STATES if s != "planned"])
def test_a_session_can_only_be_inserted_planned(conn, state):
    """planned is the one state with no legal origin: it is reached by INSERT alone."""
    fields = {"state": state, **rows.STATE_FIELDS[state]}
    names = ", ".join(["planned_start", "planned_end", *fields])
    marks = ", ".join(["%s"] * (len(fields) + 2))
    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState, match="created planned"):
        conn.execute(
            f"INSERT INTO collection_sessions ({names}) VALUES ({marks})",
            [rows.T0, rows.T1, *fields.values()],
        )


# --- required and forbidden fields on entry ---------------------------------------------------

MISSING = {
    "active without opened_at": ("planned", "active", {"opened_at": None}),
    "closing without closed_at": ("active", "closing", {"closed_at": None}),
    "sealed without sealed_at": ("draining", "sealed", {"sealed_at": None}),
    "sealed without drain_outcome": ("draining", "sealed", {"drain_outcome": None}),
    "failed without failure_reason": ("active", "failed", {"failure_reason": None}),
    "failed with a blank failure_reason": ("active", "failed", {"failure_reason": "   "}),
}


@pytest.mark.parametrize(("origin", "target", "override"), MISSING.values(), ids=MISSING.keys())
def test_required_fields_are_enforced_on_entry(conn, origin, target, override):
    sid = _origin(conn, origin)
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.advance(conn, sid, target, **override)
    assert _state(conn, sid) == origin


FORBIDDEN = {
    "closing with sealed_at": ("active", "closing", {"sealed_at": rows.T2}),
    "draining with drain_outcome": ("closing", "draining", {"drain_outcome": "complete"}),
    "draining with failure_reason": ("closing", "draining", {"failure_reason": "x"}),
    "sealed with failure_reason": ("draining", "sealed", {"failure_reason": "x"}),
    "failed with drain_outcome": ("active", "failed", {"drain_outcome": "complete"}),
    "failed with sealed_at": ("draining", "failed", {"sealed_at": rows.T2}),
}


@pytest.mark.parametrize(("origin", "target", "override"), FORBIDDEN.values(), ids=FORBIDDEN.keys())
def test_forbidden_fields_are_refused_on_entry(conn, origin, target, override):
    sid = _origin(conn, origin)
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.advance(conn, sid, target, **override)
    assert _state(conn, sid) == origin


@pytest.mark.parametrize("outcome", ["complete", "incomplete"])
def test_both_drain_outcomes_are_accepted_on_seal(conn, outcome):
    sid = _origin(conn, "draining")
    rows.advance(conn, sid, "sealed", drain_outcome=outcome)


def test_an_unknown_drain_outcome_is_refused(conn):
    sid = _origin(conn, "draining")
    with pytest.raises(psycopg.errors.CheckViolation):
        rows.advance(conn, sid, "sealed", drain_outcome="partial")


# --- write-once -----------------------------------------------------------------------------------

WRITE_ONCE = {
    "opened_at changed": ("closing", "draining", {"opened_at": "2026-10-09T07:00Z"}),
    "opened_at nulled": ("closing", "draining", {"opened_at": None}),
    "closed_at changed": ("draining", "sealed", {"closed_at": "2026-10-09T09:30Z"}),
    "closed_at nulled": ("draining", "failed", {"closed_at": None}),
}


@pytest.mark.parametrize(
    ("origin", "target", "override"), WRITE_ONCE.values(), ids=WRITE_ONCE.keys()
)
def test_timestamps_are_write_once(conn, origin, target, override):
    sid = _origin(conn, origin)
    with pytest.raises(psycopg.errors.RestrictViolation, match="write-once"):
        rows.advance(conn, sid, target, **override)
    assert _state(conn, sid) == origin


def test_a_rewrite_of_a_set_timestamp_is_refused_even_in_a_same_state_update(conn):
    sid = _origin(conn, "active")
    with pytest.raises(psycopg.errors.RestrictViolation, match="write-once"):
        conn.execute(
            "UPDATE collection_sessions SET opened_at = %s WHERE id = %s",
            ("2026-10-09T07:00Z", sid),
        )


def test_the_planned_window_is_editable_only_while_planned(conn):
    sid = _origin(conn, "planned")
    conn.execute(
        "UPDATE collection_sessions SET planned_end = %s WHERE id = %s", ("2026-10-09T10:00Z", sid)
    )
    rows.advance(conn, sid, "active")
    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
        conn.execute(
            "UPDATE collection_sessions SET planned_end = %s WHERE id = %s",
            ("2026-10-09T11:00Z", sid),
        )
    sid2 = _origin(conn, "planned")
    with pytest.raises(psycopg.errors.RestrictViolation, match="fixed"):
        rows.advance(conn, sid2, "active", planned_start="2026-10-09T07:30Z")


def test_a_same_state_update_is_refused_outside_planned(conn):
    for state in ("active", "closing", "draining"):
        sid = _origin(conn, state)
        with pytest.raises(
            psycopg.errors.ObjectNotInPrerequisiteState, match="only a state transition"
        ):
            conn.execute("UPDATE collection_sessions SET state = %s WHERE id = %s", (state, sid))


def test_identity_columns_are_immutable(conn):
    sid = _origin(conn, "planned")
    with pytest.raises(psycopg.errors.RestrictViolation, match="identity"):
        conn.execute(
            "UPDATE collection_sessions SET created_at = now() - interval '1 day' WHERE id = %s",
            (sid,),
        )


# --- terminal states ------------------------------------------------------------------------------

TERMINAL_UPDATES = {
    "state": "UPDATE collection_sessions SET state = %(state)s WHERE id = %(id)s",
    "planned_start": "UPDATE collection_sessions SET planned_start = planned_start - interval '1 hour' WHERE id = %(id)s",
    "sealed_at": "UPDATE collection_sessions SET sealed_at = now() WHERE id = %(id)s",
    "drain_outcome": "UPDATE collection_sessions SET drain_outcome = 'incomplete' WHERE id = %(id)s",
    "failure_reason": "UPDATE collection_sessions SET failure_reason = 'rewritten' WHERE id = %(id)s",
    "opened_at": "UPDATE collection_sessions SET opened_at = NULL WHERE id = %(id)s",
}


@pytest.mark.parametrize("terminal", ["sealed", "failed"])
@pytest.mark.parametrize("column", TERMINAL_UPDATES)
def test_terminal_sessions_accept_no_update_of_any_column(conn, terminal, column):
    sid = _origin(conn, terminal)
    with pytest.raises(psycopg.errors.RestrictViolation, match="terminal"):
        conn.execute(TERMINAL_UPDATES[column], {"id": sid, "state": terminal})


@pytest.mark.parametrize("terminal", ["sealed", "failed"])
def test_a_same_state_write_to_a_terminal_session_is_refused(conn, terminal):
    sid = _origin(conn, terminal)
    with pytest.raises(psycopg.errors.RestrictViolation, match="terminal"):
        conn.execute("UPDATE collection_sessions SET state = %s WHERE id = %s", (terminal, sid))


def test_failed_can_never_become_sealed_so_it_can_never_be_run_input(conn):
    sid = _origin(conn, "failed")
    with pytest.raises(REFUSED):
        rows.advance(conn, sid, "sealed")
    is_sealed = conn.execute(
        "SELECT is_sealed FROM collection_sessions WHERE id = %s", (sid,)
    ).fetchone()[0]
    assert is_sealed is False


def test_only_a_planned_session_may_be_deleted(conn):
    gone = _origin(conn, "planned")
    conn.execute("DELETE FROM collection_sessions WHERE id = %s", (gone,))
    for state in ("active", "closing", "draining", "sealed", "failed"):
        sid = _origin(conn, state)
        with pytest.raises(psycopg.errors.RestrictViolation, match="not deleted"):
            conn.execute("DELETE FROM collection_sessions WHERE id = %s", (sid,))


# --- sealing requires every ok result to have its response (B-5b, path 15f) ----------------------


def test_a_session_cannot_seal_while_an_ok_result_has_no_response(conn):
    sid, pid = _origin(conn, "active"), rows.new_provider(conn)
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "ok")
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    with pytest.raises(
        psycopg.errors.ObjectNotInPrerequisiteState, match="cannot seal.*1 ok result"
    ):
        rows.advance(conn, sid, "sealed")
    assert _state(conn, sid) == "draining"

    rows.new_response(conn, aid, sid)  # finishing accepted work is admitted during drain
    rows.advance(conn, sid, "sealed")
    assert _state(conn, sid) == "sealed"


def test_the_same_session_can_instead_reach_failed(conn):
    """If the bytes cannot be persisted, capture integrity cannot be established: failed."""
    sid, pid = _origin(conn, "active"), rows.new_provider(conn)
    aid = rows.new_attempt(conn, sid, pid)
    rows.new_result(conn, aid, sid, "ok")
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
        rows.advance(conn, sid, "sealed")
    rows.advance(conn, sid, "failed", failure_reason="payload store unwritable during drain")
    assert _state(conn, sid) == "failed"


def test_non_ok_results_and_unresolved_attempts_do_not_block_sealing(conn):
    sid, pid = _origin(conn, "active"), rows.new_provider(conn)
    for outcome in ("timeout", "http_error", "rate_limited"):
        rows.new_result(conn, rows.new_attempt(conn, sid, pid), sid, outcome)
    rows.new_attempt(conn, sid, pid)  # no result at all
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    rows.advance(conn, sid, "sealed")


def test_the_precondition_counts_every_missing_response(conn):
    sid, pid = _origin(conn, "active"), rows.new_provider(conn)
    for _ in range(3):
        rows.new_result(conn, rows.new_attempt(conn, sid, pid), sid, "ok")
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState, match="3 ok result"):
        rows.advance(conn, sid, "sealed")
