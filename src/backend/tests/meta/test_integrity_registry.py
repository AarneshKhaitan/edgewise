"""The three meta-tests (Build Plan section 23; acceptance B-7, B-8, B-9), plus B-1's coverage.

Six of twelve revisions of the plan found one shape of defect: a rule applied to N cases and not
the N+1th. These make each variant a build failure. They run against the migrated schema at head
and the registry in app/models/integrity.py, so a later MR that adds a relation, a state or a
lock-guarded path without the matching registry entry and tests fails here, not in review.
"""

import pytest

from app.models.integrity import (
    APP_PRIVILEGES,
    EXEMPT,
    GUARDED,
    PATHS,
    STATE_MACHINES,
)
from tests.support.db import connect
from tests.support.registry_checks import (
    collect_path_markers,
    driver_problems,
    parse_check_states,
    race_problems,
    read_schema,
    rejection_problems,
    relation_problems,
    state_machine_problems,
)
from tests.support.state_drivers import DRIVERS

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", level="foundation"),
]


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


VIOLATORS = {name: fn for d in DRIVERS.values() for name, fn in d.violators.items()}


def _db_states(conn) -> dict[tuple[str, str], set[str]]:
    found = {}
    for table, column in STATE_MACHINES:
        mentions = [
            definition
            for (definition,) in conn.execute(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = %s::regclass AND contype = 'c' ORDER BY conname",
                (table,),
            ).fetchall()
            if f"({column} = ANY" in definition
        ]
        # The column's own domain CHECK, not one that merely mentions some of its states (e.g.
        # explanation_jobs_settled_iff_terminal); catalog order must not decide which is read.
        domain = [d for d in mentions if d.startswith(f"CHECK (({column} = ANY")]
        if domain or mentions:
            found[(table, column)] = parse_check_states((domain or mentions)[0])
    return found


def test_every_state_has_its_declared_rules_enforced(conn):
    structural = state_machine_problems(STATE_MACHINES, _db_states(conn), VIOLATORS)
    structural += driver_problems(STATE_MACHINES, DRIVERS)
    assert not structural, "state machine declarations:" + _bullets(structural)

    for (table, column), rules in STATE_MACHINES.items():
        driver = DRIVERS[(table, column)]  # driver_problems above guarantees presence
        for state, rule in rules.items():
            # Terminal: no UPDATE of any column and no DELETE, behaviourally.
            if rule.terminal:
                row_id = driver.new(conn, state)
                touch = driver.touch_column
                with pytest.raises(driver.refused):
                    conn.execute(f"UPDATE {table} SET {touch} = {touch} WHERE id = %s", (row_id,))
                with pytest.raises(driver.refused):
                    conn.execute(f"DELETE FROM {table} WHERE id = %s", (row_id,))

            # Origins: every state that is not a declared origin must be refused.
            for origin in rules:
                if origin == state or origin in rule.origins:
                    continue
                row_id = driver.new(conn, origin)
                with pytest.raises(driver.refused):
                    driver.advance(conn, row_id, state)

            # An entry predicate must be enforced: violate it and the transition is refused.
            if rule.entry_predicate:
                with pytest.raises(driver.violation_refused):
                    driver.violators[rule.entry_predicate](conn)


# --- B-9: every lock-guarded path has a race test --------------------------------------------------------------


def test_every_lock_protocol_path_has_a_race_test():
    problems = race_problems(PATHS, collect_path_markers())
    assert not problems, "lock-guarded paths without a race test:" + _bullets(problems)


# --- B-1: and every path has a rejection test --------------------------------------------------------------------


def test_every_registered_path_has_a_rejection_test():
    problems = rejection_problems(PATHS, collect_path_markers())
    assert not problems, "paths without a rejection test:" + _bullets(problems)
