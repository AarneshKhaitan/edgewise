"""Revision 0004: asserted at that revision, not at head (B-10, B-11)."""

import pytest

from tests.support.db import connect, run_alembic, tables

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]

REV = "0004_integrity_guards"

TRIGGERS = {
    ("poll_attempts", "poll_attempts_append_only"),
    ("poll_attempt_results", "poll_attempt_results_append_only"),
    ("poll_responses", "poll_responses_append_only"),
    ("poll_attempts", "poll_attempts_session_active"),
    ("poll_attempt_results", "poll_attempt_results_session_not_sealed"),
    ("poll_responses", "poll_responses_session_not_sealed"),
    ("collection_sessions", "collection_sessions_transition"),
    ("collection_sessions", "collection_sessions_no_delete"),
    ("collection_sessions", "collection_sessions_insert_planned"),
    ("providers", "providers_slug_immutable"),
}
FUNCTIONS = {
    "forbid_update_delete",
    "assert_session_active",
    "assert_session_not_sealed",
    "enforce_session_transition",
    "forbid_session_delete",
    "enforce_session_insert",
    "providers_slug_immutable",
}


def _triggers(url):
    with connect(url, autocommit=True) as c:
        return set(
            c.execute(
                "SELECT c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE NOT t.tgisinternal"
            ).fetchall()
        )


def _functions(url):
    with connect(url, autocommit=True) as c:
        return {
            r[0]
            for r in c.execute(
                "SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace"
            ).fetchall()
        }


def test_triggers_and_functions_at_this_revision(database_at):
    url = database_at(REV)
    assert tables(url) == {
        "alembic_version",
        "collection_sessions",
        "providers",
        "poll_attempts",
        "poll_attempt_results",
        "poll_responses",
    }
    assert _triggers(url) == TRIGGERS
    assert _functions(url) == FUNCTIONS


def test_previous_revision_has_no_triggers(database_at):
    url = database_at("0003_raw_capture")
    assert _triggers(url) == set()
    assert _functions(url) == set()


def test_round_trip_twice(database_at):
    url = database_at("0003_raw_capture")
    for _ in range(2):
        run_alembic(url, "upgrade", REV)
        assert _triggers(url) == TRIGGERS
        run_alembic(url, "downgrade", "0003_raw_capture")
        assert _triggers(url) == set()
        assert _functions(url) == set()
