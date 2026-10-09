"""Race tests for the trigger-acquired lock paths 13, 15 and 15b (B-2).

One transaction writes a capture while another moves the session on. The outcome must be one
of exactly two serialisations (Record 3.3):

  insert commits first -> the insert succeeds, and the session ends up moved on with the
                          capture included;
  move commits first   -> the insert is refused, and the session ends up moved on with the
                          capture absent;

and in both, no capture row exists whose session was not in an admissible state when it was
written. Each order is forced and observed, then a randomised loop checks that natural
contention never produces a third outcome.

Path 13 has a subtlety worth stating. Sealing already requires every ok result to have its
response (path 15f), so a session with a response still pending cannot be sealed by anyone:
"seal commits first" is unreachable for it. The lock still decides the race against the
other terminal transition, failed, which has no such precondition, so path 13 is tested
against both.
"""

import random
import threading

import psycopg
import pytest

from tests.support import rows
from tests.support.db import connect
from tests.support.race import Worker, wait_until_blocked

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", level="foundation"),
]

NOT_ADMISSIBLE = psycopg.errors.ObjectNotInPrerequisiteState
SEAL = "UPDATE collection_sessions SET state='sealed', sealed_at=%s, drain_outcome='complete' WHERE id=%s"
FAIL = "UPDATE collection_sessions SET state='failed', failure_reason='race' WHERE id=%s"
CLOSE = "UPDATE collection_sessions SET state='closing', closed_at=%s WHERE id=%s"


@pytest.fixture(scope="module")
def url(database_at) -> str:
    return database_at("0004_integrity_guards")


@pytest.fixture
def provider(url):
    with connect(url, autocommit=True) as c:
        return rows.new_provider(c)


def _setup(url, provider, state):
    with connect(url, autocommit=True) as c:
        sid = rows.new_session(c, "active")
        aid = rows.new_attempt(c, sid, provider)
        for step in rows.PATH[state][2:]:
            rows.advance(c, sid, step)
        return sid, aid


def _scalar(url, sql, params=()):
    with connect(url, autocommit=True) as c:
        return c.execute(sql, params).fetchone()[0]


def _state(url, sid):
    return _scalar(url, "SELECT state FROM collection_sessions WHERE id=%s", (sid,))


def _insert_result(aid, sid):
    sql = (
        "INSERT INTO poll_attempt_results (attempt_id, session_id, outcome, completed_at, "
        "http_status, error_class) VALUES (%s, %s, 'timeout', now(), NULL, 'timeout')"
    )
    return sql, (aid, sid)


def _insert_attempt(sid, provider):
    sql = (
        "INSERT INTO poll_attempts (session_id, provider_id, requested_at, request_digest) "
        "VALUES (%s, %s, now(), %s)"
    )
    return sql, (sid, provider, rows.sha(b"race"))


def _insert_response(aid, sid):
    digest = rows.sha(b"race-body")
    sql = (
        "INSERT INTO poll_responses (attempt_id, session_id, is_ok, received_at, body_sha256, "
        "payload_ref) VALUES (%s, %s, true, now(), %s, %s)"
    )
    return sql, (aid, sid, digest, rows.ref_of(digest))


def _force(url, write, move, *, writer_first):
    """Force one serialisation and return (writer_error, mover_error)."""
    writer = Worker(url, *write)
    mover = Worker(url, *move)
    try:
        if writer_first:
            writer.run_now()  # holds FOR SHARE on the session row, uncommitted
            mover.start()
            wait_until_blocked(url, mover.pid)  # the exclusive row lock conflicts with it
            writer.commit()
            mover.join()
            mover.commit()
        else:
            mover.run_now()  # holds the exclusive row lock, uncommitted
            writer.start()
            wait_until_blocked(url, writer.pid)  # FOR SHARE conflicts with it
            mover.commit()
            writer.join()
            writer.rollback()
        return writer.error, mover.error
    finally:
        writer.close()
        mover.close()


# --- path 15b: a result against a seal ---------------------------------------------------------------


@pytest.mark.path("15b", "race")
def test_path_15b_result_commits_first_then_seal_includes_it(url, provider):
    sid, aid = _setup(url, provider, "draining")
    w_err, m_err = _force(
        url, _insert_result(aid, sid), (SEAL, ("2026-10-09T09:01Z", sid)), writer_first=True
    )
    assert w_err is None and m_err is None
    assert _state(url, sid) == "sealed"
    assert (
        _scalar(url, "SELECT count(*) FROM poll_attempt_results WHERE session_id=%s", (sid,)) == 1
    )


@pytest.mark.path("15b", "race")
def test_path_15b_seal_commits_first_then_result_is_refused(url, provider):
    sid, aid = _setup(url, provider, "draining")
    w_err, m_err = _force(
        url, _insert_result(aid, sid), (SEAL, ("2026-10-09T09:01Z", sid)), writer_first=False
    )
    assert m_err is None
    assert isinstance(w_err, NOT_ADMISSIBLE) and "captures are closed" in str(w_err)
    assert _state(url, sid) == "sealed"
    assert (
        _scalar(url, "SELECT count(*) FROM poll_attempt_results WHERE session_id=%s", (sid,)) == 0
    )


@pytest.mark.path("15b", "race")
def test_path_15b_against_a_failure_instead_of_a_seal(url, provider):
    for writer_first, expected_rows in ((True, 1), (False, 0)):
        sid, aid = _setup(url, provider, "draining")
        w_err, m_err = _force(
            url, _insert_result(aid, sid), (FAIL, (sid,)), writer_first=writer_first
        )
        assert m_err is None and (w_err is None) == writer_first
        assert _state(url, sid) == "failed"
        count = _scalar(
            url, "SELECT count(*) FROM poll_attempt_results WHERE session_id=%s", (sid,)
        )
        assert count == expected_rows


# --- path 13: a response against a seal or a failure ----------------------------------------------------


def _with_ok_result(url, provider, state="draining"):
    sid, aid = _setup(url, provider, "active")
    with connect(url, autocommit=True) as c:
        rows.new_result(c, aid, sid, "ok")
        for step in rows.PATH[state][2:]:
            rows.advance(c, sid, step)
    return sid, aid


@pytest.mark.path("13", "race")
def test_path_13_response_commits_first_then_seal_includes_it(url, provider):
    sid, aid = _with_ok_result(url, provider)
    w_err, m_err = _force(
        url, _insert_response(aid, sid), (SEAL, ("2026-10-09T09:01Z", sid)), writer_first=True
    )
    assert w_err is None and m_err is None
    assert _state(url, sid) == "sealed"
    assert _scalar(url, "SELECT count(*) FROM poll_responses WHERE session_id=%s", (sid,)) == 1


@pytest.mark.path("13", "race")
def test_path_13_seal_cannot_overtake_a_pending_response(url, provider):
    """Seal first is unreachable here: the entry precondition refuses to seal around a pending
    response, so the response lands and the session stays draining."""
    sid, aid = _with_ok_result(url, provider)
    seal = Worker(url, SEAL, ("2026-10-09T09:01Z", sid)).run_now()
    try:
        assert isinstance(seal.error, NOT_ADMISSIBLE) and "cannot seal" in str(seal.error)
    finally:
        seal.rollback()
        seal.close()
    with connect(url, autocommit=True) as c:
        rows.new_response(c, aid, sid)
    assert _state(url, sid) == "draining"


@pytest.mark.path("13", "race")
def test_path_13_against_a_failure_decided_by_the_lock(url, provider):
    for writer_first, expected_rows in ((True, 1), (False, 0)):
        sid, aid = _with_ok_result(url, provider)
        w_err, m_err = _force(
            url, _insert_response(aid, sid), (FAIL, (sid,)), writer_first=writer_first
        )
        assert m_err is None and (w_err is None) == writer_first
        assert _state(url, sid) == "failed"
        count = _scalar(url, "SELECT count(*) FROM poll_responses WHERE session_id=%s", (sid,))
        assert count == expected_rows
        if not writer_first:
            assert isinstance(w_err, NOT_ADMISSIBLE) and "captures are closed" in str(w_err)


# --- path 15: an attempt against the session leaving active ---------------------------------------------


@pytest.mark.path("15", "race")
def test_path_15_attempt_commits_first_then_the_session_closes(url, provider):
    sid, _ = _setup(url, provider, "active")
    w_err, m_err = _force(
        url, _insert_attempt(sid, provider), (CLOSE, ("2026-10-09T09:00Z", sid)), writer_first=True
    )
    assert w_err is None and m_err is None
    assert _state(url, sid) == "closing"
    assert _scalar(url, "SELECT count(*) FROM poll_attempts WHERE session_id=%s", (sid,)) == 2


@pytest.mark.path("15", "race")
def test_path_15_close_commits_first_then_the_attempt_is_refused(url, provider):
    sid, _ = _setup(url, provider, "active")
    w_err, m_err = _force(
        url, _insert_attempt(sid, provider), (CLOSE, ("2026-10-09T09:00Z", sid)), writer_first=False
    )
    assert m_err is None
    assert isinstance(w_err, NOT_ADMISSIBLE) and "new attempts are not accepted" in str(w_err)
    assert _state(url, sid) == "closing"
    assert _scalar(url, "SELECT count(*) FROM poll_attempts WHERE session_id=%s", (sid,)) == 1


@pytest.mark.path("15", "race")
def test_path_15_an_attempt_against_a_seal_is_refused_in_either_order(url, provider):
    """Nothing to interleave: an attempt is inadmissible once the session left active, so the
    insert fails at once and holds no lock. Both orders are refused."""
    for seal_first in (True, False):
        sid, _ = _setup(url, provider, "draining")
        with connect(url, autocommit=True) as c:
            if seal_first:
                c.execute(SEAL, ("2026-10-09T09:01Z", sid))
            with pytest.raises(NOT_ADMISSIBLE):
                c.execute(*_insert_attempt(sid, provider))
            if not seal_first:
                c.execute(SEAL, ("2026-10-09T09:01Z", sid))
        assert _scalar(url, "SELECT count(*) FROM poll_attempts WHERE session_id=%s", (sid,)) == 1


# --- natural contention: no third outcome -------------------------------------------------------------


def _stress(url, provider, make_session, write_factory, move_factory, rounds=15):
    """Launch writer and mover together; every round must land in one of the two serialisations."""
    outcomes = set()
    for _ in range(rounds):
        sid, aid = make_session()
        writer = Worker(url, *write_factory(aid, sid))
        mover = Worker(url, *move_factory(sid))
        barrier = threading.Barrier(2)
        jitter = random.Random().random() / 50

        def go(worker, delay, barrier=barrier):
            barrier.wait()
            threading.Event().wait(delay)
            worker._run()
            # Commit at once, as a real client would: a transaction left open would make the
            # other wait out its lock timeout and the test would measure the harness.
            worker.rollback() if worker.error else worker.commit()

        threads = [
            threading.Thread(target=go, args=(writer, jitter)),
            threading.Thread(target=go, args=(mover, 0.0)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        writer.close()
        mover.close()

        captured = _scalar(
            url, "SELECT count(*) FROM poll_attempt_results WHERE session_id=%s", (sid,)
        )
        final = _state(url, sid)
        assert mover.error is None, f"the session move itself must not fail: {mover.error}"
        assert final == "sealed"
        # Writer succeeded <=> the capture exists. Anything else is a third outcome.
        assert (writer.error is None) == (captured == 1), (writer.error, captured)
        if writer.error is not None:
            assert isinstance(writer.error, NOT_ADMISSIBLE)
        outcomes.add("included" if captured else "refused")
    return outcomes


@pytest.mark.path("15b", "race")
def test_path_15b_natural_contention_never_produces_a_third_outcome(url, provider):
    _stress(
        url,
        provider,
        make_session=lambda: _setup(url, provider, "draining"),
        write_factory=lambda aid, sid: _insert_result(aid, sid),
        move_factory=lambda sid: (SEAL, ("2026-10-09T09:01Z", sid)),
    )
