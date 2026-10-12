"""The three meta-tests (Build Plan section 23; acceptance B-7, B-8, B-9), plus B-1's coverage.

Six of twelve revisions of the plan found one shape of defect: a rule applied to N cases and not
the N+1th. These make each variant a build failure. They run against the migrated schema at head
and the registry in app/models/integrity.py, so a later MR that adds a relation, a state or a
lock-guarded path without the matching registry entry and tests fails here, not in review.
"""

import psycopg
import pytest

from app.models.integrity import (
    APP_PRIVILEGES,
    EXEMPT,
    GUARDED,
    PATHS,
    STATE_MACHINES,
)
from tests.support import rows
from tests.support.db import connect
from tests.support.registry_checks import (
    collect_path_markers,
    parse_check_states,
    race_problems,
    read_schema,
    rejection_problems,
    relation_problems,
    state_machine_problems,
)

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", level="foundation"),
]

REFUSED = (psycopg.errors.ObjectNotInPrerequisiteState, psycopg.errors.RestrictViolation)


@pytest.fixture(scope="module")
def url(database_at) -> str:
    return database_at("head")


@pytest.fixture
def conn(url):
    with connect(url, autocommit=True) as c:
        yield c


def _bullets(problems: list[str]) -> str:
    return "\n  - " + "\n  - ".join(problems)


# --- B-7: every relation is guarded, per operation --------------------------------------------------------


def test_every_relation_is_guarded(conn):
    problems = relation_problems(read_schema(conn), GUARDED, EXEMPT, APP_PRIVILEGES)
    assert not problems, "relations without a true disposition:" + _bullets(problems)


# --- B-8: every state has its declared rules enforced -------------------------------------------------------


def _violate_sealed_predicate(conn) -> None:
    """Make the sealing precondition false, then try to seal."""
    sid, pid = rows.new_session(conn, "active"), rows.new_provider(conn)
    rows.new_result(conn, rows.new_attempt(conn, sid, pid), sid, "ok")  # an ok result, no response
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    rows.advance(conn, sid, "sealed")


VIOLATORS = {"sealed_requires_every_ok_response": _violate_sealed_predicate}


def _db_states(conn) -> dict[tuple[str, str], set[str]]:
    found = {}
    for table, column in STATE_MACHINES:
        for (definition,) in conn.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = %s::regclass AND contype = 'c'",
            (table,),
        ).fetchall():
            if definition.startswith(f"CHECK ({column} = ANY") or f"({column} = ANY" in definition:
                found[(table, column)] = parse_check_states(definition)
    return found


def test_every_state_has_its_declared_rules_enforced(conn):
    structural = state_machine_problems(STATE_MACHINES, _db_states(conn), VIOLATORS)
    assert not structural, "state machine declarations:" + _bullets(structural)

    for (table, column), rules in STATE_MACHINES.items():
        assert (table, column) == ("collection_sessions", "state"), "add a driver for this machine"
        for state, rule in rules.items():
            # Terminal: no UPDATE of any column and no DELETE, behaviourally.
            if rule.terminal:
                sid = rows.new_session(conn, state)
                with pytest.raises(REFUSED):
                    conn.execute(
                        f"UPDATE {table} SET planned_end = planned_end WHERE id = %s", (sid,)
                    )
                with pytest.raises(REFUSED):
                    conn.execute(f"DELETE FROM {table} WHERE id = %s", (sid,))

            # Origins: every state that is not a declared origin must be refused.
            for origin in rules:
                if origin == state or origin in rule.origins:
                    continue
                sid = rows.new_session(conn, origin)
                with pytest.raises(REFUSED):
                    rows.advance(conn, sid, state)

            # An entry predicate must be enforced: violate it and the transition is refused.
            if rule.entry_predicate:
                with pytest.raises(REFUSED):
                    VIOLATORS[rule.entry_predicate](conn)


# --- B-9: every lock-guarded path has a race test --------------------------------------------------------------


def test_every_lock_protocol_path_has_a_race_test():
    problems = race_problems(PATHS, collect_path_markers())
    assert not problems, "lock-guarded paths without a race test:" + _bullets(problems)


# --- B-1: and every path has a rejection test --------------------------------------------------------------------


def test_every_registered_path_has_a_rejection_test():
    problems = rejection_problems(PATHS, collect_path_markers())
    assert not problems, "paths without a rejection test:" + _bullets(problems)
