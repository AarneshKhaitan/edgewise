"""Each meta-test checker, shown to FAIL when its class of omission is introduced (B-7, B-8, B-9).

A check that has only ever passed proves nothing: it may be asserting something that is true
whatever the code does. Here every checker is given the real registry and a live-shaped schema,
then a copy with one omission introduced, and must report exactly that omission. These call the
same functions the meta-tests call; none recomputes the condition.
"""

import copy
from dataclasses import replace

import pytest

from app.models.integrity import (
    APP_PRIVILEGES,
    EXEMPT,
    GUARDED,
    PATHS,
    STATE_MACHINES,
    Guard,
    Mechanism,
    StateRule,
)
from tests.support.registry_checks import (
    LiveSchema,
    TriggerInfo,
    driver_problems,
    path_coverage_problems,
    race_problems,
    relation_problems,
    state_machine_problems,
)

pytestmark = pytest.mark.req("DATA-01", level="foundation")

TABLES = {
    "collection_sessions",
    "providers",
    "poll_attempts",
    "poll_attempt_results",
    "poll_responses",
    "venues",
    "events",
    "canonical_outcomes",
    "provider_markets",
    "venue_outcome_map",
    "session_derivations",
    "response_derivations",
    "response_markets",
    "market_derivations",
    "market_snapshots",
    "venue_observations",
    "outcome_quotes",
    "derived_quotes",
    "quote_confirmations",
    "detector_scopes",
    "detector_inputs",
    "detector_checkpoints",
    "discrepancies",
    "discrepancy_quotes",
    "detector_input_quotes",
    "episodes",
    "episode_revisions",
    "detector_scope_finalizations",
    "feed_health_events",
    "feed_health_state",
    # Wave 4 MR-A (WAVE-04-ACCEPTANCE §17)
    "analysts",
    "llm_prices",
    "explanation_request_packets",
    "llm_response_artifacts",
    "budget_ledger",
    "budget_daily_usage",
    "evidence_items",
    "evidence_snapshots",
    "evidence_snapshot_items",
    "explanation_job_transitions",
    "explanation_jobs",
    "explanation_job_evidence",
    "explanation_attempts",
    "explanation_attempt_results",
    "budget_reservations",
    "budget_reservation_settlements",
    "explanations",
    "explanation_evidence",
    "eval_datasets",
    "eval_cases",
    "backtest_runs",
    "run_input_manifests",
    "run_input_sessions",
    "run_leases",
    "run_case_inputs",
    "run_case_results",
    "backtest_results",
    "capture_requests",
    "venue_probes",
    "alembic_version",
}


def _live() -> LiveSchema:
    """A schema consistent with the registry, built from the registry's own claims."""
    live = LiveSchema(
        tables=set(TABLES),
        referenced_by_fk={
            "providers",
            "venues",
            "collection_sessions",
            "episodes",
            "episode_revisions",
            "feed_health_events",
            "analysts",
            "budget_ledger",
            "eval_datasets",
            "backtest_runs",
        },
    )
    for table in GUARDED:
        live.own_constraints[table] = {"c", "f", "u"}
        ops = frozenset({"INSERT", "UPDATE", "DELETE"})
        live.triggers[table] = [
            TriggerInfo("t_all", True, ops, "RAISE"),
            TriggerInfo("t_lock", True, frozenset({"INSERT"}), "SELECT 1 FOR SHARE"),
        ]
    return live


def test_the_unbroken_fixture_is_clean():
    assert relation_problems(_live(), GUARDED, EXEMPT, APP_PRIVILEGES) == []


# --- meta-test 1 ---------------------------------------------------------------------------------------


def test_an_unregistered_relation_is_reported():
    live = _live()
    live.tables.add("quietly_added_table")
    problems = relation_problems(live, GUARDED, EXEMPT, APP_PRIVILEGES)
    assert problems == [
        "relation quietly_added_table exists but has no disposition (GUARDED) or exemption (EXEMPT)"
    ]


def test_a_missing_operation_disposition_is_reported():
    broken = copy.deepcopy(GUARDED)
    del broken["poll_responses"][
        "INSERT"
    ]  # the Phase 1 lesson: UPDATE/DELETE guarded, INSERT forgotten
    assert "poll_responses.INSERT has no disposition" in relation_problems(
        _live(), broken, EXEMPT, APP_PRIVILEGES
    )


def test_an_empty_disposition_is_reported():
    broken = copy.deepcopy(GUARDED)
    broken["poll_attempts"]["DELETE"] = ()
    assert "poll_attempts.DELETE has no disposition" in relation_problems(
        _live(), broken, EXEMPT, APP_PRIVILEGES
    )


def test_an_exemption_without_a_reason_is_reported():
    assert any(
        "gives no reason" in p
        for p in relation_problems(
            _live(), GUARDED, {**EXEMPT, "alembic_version": "  "}, APP_PRIVILEGES
        )
    )


def test_unrestricted_by_design_needs_a_written_reason():
    broken = copy.deepcopy(GUARDED)
    broken["poll_attempts"]["UPDATE"] = (Guard(Mechanism.UNRESTRICTED, ""),)
    assert any(
        "gives no reason" in p for p in relation_problems(_live(), broken, EXEMPT, APP_PRIVILEGES)
    )


def test_a_registered_relation_that_does_not_exist_is_reported():
    """Registering future relations would claim protection no test can exercise."""
    broken = copy.deepcopy(GUARDED)
    broken["future_relation"] = broken["poll_attempts"]
    assert any(
        "future_relation, which does not exist" in p
        for p in relation_problems(_live(), broken, EXEMPT, APP_PRIVILEGES)
    )


def test_a_trigger_claim_with_no_trigger_is_reported():
    live = _live()
    live.triggers["poll_attempts"] = []  # the append-only trigger is gone
    problems = relation_problems(live, GUARDED, EXEMPT, APP_PRIVILEGES)
    assert (
        "poll_attempts.UPDATE [guarded-by-trigger] claims a trigger but none fires on UPDATE"
        in problems
    )


def test_a_lock_claim_without_for_share_is_reported():
    live = _live()
    live.triggers["poll_responses"] = [
        TriggerInfo("t", True, frozenset({"INSERT"}), "no lock taken here")
    ]
    problems = relation_problems(live, GUARDED, EXEMPT, APP_PRIVILEGES)
    assert any(
        "poll_responses.INSERT [guarded-by-lock]" in p and "FOR SHARE" in p for p in problems
    )


def test_a_lock_that_fires_after_the_write_is_reported():
    live = _live()
    live.triggers["poll_attempts"] = [TriggerInfo("t", False, frozenset({"INSERT"}), "FOR SHARE")]
    assert any(
        "poll_attempts.INSERT [guarded-by-lock]" in p
        for p in relation_problems(live, GUARDED, EXEMPT, APP_PRIVILEGES)
    )


def test_a_privilege_claim_while_the_role_holds_the_privilege_is_reported():
    privileges = {**APP_PRIVILEGES, "providers": frozenset({"SELECT", "INSERT"})}
    problems = relation_problems(_live(), GUARDED, EXEMPT, privileges)
    assert any("providers.INSERT [guarded-by-privilege]" in p for p in problems)


def test_a_guard_citing_an_unknown_path_is_reported():
    broken = copy.deepcopy(GUARDED)
    broken["poll_attempts"]["UPDATE"] = (Guard(Mechanism.TRIGGER, "append-only", ("999",)),)
    assert any(
        "cites unknown path 999" in p
        for p in relation_problems(_live(), broken, EXEMPT, APP_PRIVILEGES)
    )


# --- meta-test 2 -----------------------------------------------------------------------------------------------

DB_STATES = {
    ("collection_sessions", "state"): {
        "planned",
        "active",
        "closing",
        "draining",
        "sealed",
        "failed",
    },
    ("episodes", "state"): {"open", "closed"},
    ("explanation_jobs", "state"): {"queued", "running", "done", "failed", "deferred"},
    ("backtest_runs", "state"): {"queued", "running", "completed", "partial", "failed", "aborted"},
    ("eval_datasets", "state"): {"draft", "frozen"},
}
VIOLATORS = {
    "sealed_requires_every_ok_response": object(),
    "closed_requires_close_fields": object(),
    "done_requires_ok_result": object(),
    "running_requires_a_final_manifest": object(),
    "frozen_requires_its_digest": object(),
}


def test_the_unbroken_state_machine_is_clean():
    assert state_machine_problems(STATE_MACHINES, DB_STATES, VIOLATORS) == []


def test_a_state_added_to_the_schema_without_rules_is_reported():
    states = {k: v | {"archived"} for k, v in DB_STATES.items()}
    assert any(
        "differ from the CHECK" in p
        for p in state_machine_problems(STATE_MACHINES, states, VIOLATORS)
    )


def test_a_declared_state_missing_from_the_schema_is_reported():
    states = {k: v - {"failed"} for k, v in DB_STATES.items()}
    assert any(
        "differ from the CHECK" in p
        for p in state_machine_problems(STATE_MACHINES, states, VIOLATORS)
    )


def test_gc_eligibility_without_an_entry_predicate_is_reported():
    """GC-eligibility is a deletion right; how a row acquires it is exactly what matters."""
    machines = copy.deepcopy(STATE_MACHINES)
    machines[("collection_sessions", "state")]["failed"] = StateRule(
        frozenset({"active"}), terminal=True, gc_eligible=True
    )
    assert any(
        "GC-eligible with no entry predicate" in p
        for p in state_machine_problems(machines, DB_STATES, VIOLATORS)
    )


def test_a_predicate_with_no_violating_test_is_reported():
    assert any(
        "no test that violates it" in p
        for p in state_machine_problems(STATE_MACHINES, DB_STATES, {})
    )


def test_missing_state_machine_constraint_is_reported():
    assert any(
        "no CHECK constraint" in p for p in state_machine_problems(STATE_MACHINES, {}, VIOLATORS)
    )


def test_unknown_origin_is_reported():
    machines = copy.deepcopy(STATE_MACHINES)
    machines[("collection_sessions", "state")]["active"] = replace(
        machines[("collection_sessions", "state")]["active"], origins=frozenset({"nowhere"})
    )
    assert any(
        "unknown origins" in p for p in state_machine_problems(machines, DB_STATES, VIOLATORS)
    )


def test_every_registered_machine_has_a_driver():
    from tests.support.state_drivers import DRIVERS

    assert driver_problems(STATE_MACHINES, DRIVERS) == []


def test_a_machine_registered_without_a_driver_is_reported():
    """E-13: the driver extension is observed to fail, not only to pass."""
    from tests.support.state_drivers import DRIVERS

    machines = {**STATE_MACHINES, ("future_runs", "state"): {"queued": StateRule(frozenset())}}
    assert driver_problems(machines, DRIVERS) == [
        "future_runs.state: no driver registered; add a driver for this machine"
    ]
    for key in (
        ("explanation_jobs", "state"),
        ("backtest_runs", "state"),
        ("eval_datasets", "state"),
    ):
        without = {k: v for k, v in DRIVERS.items() if k != key}  # D-5: each Wave 4 driver counts
        assert driver_problems(STATE_MACHINES, without) == [
            f"{key[0]}.state: no driver registered; add a driver for this machine"
        ]
    without_episodes = {k: v for k, v in DRIVERS.items() if k != ("episodes", "state")}
    assert driver_problems(STATE_MACHINES, without_episodes) == [
        "episodes.state: no driver registered; add a driver for this machine"
    ]


# --- meta-test 3 -------------------------------------------------------------------------------------------------


def _full_coverage():
    collected = []
    for path_id, spec in PATHS.items():
        collected.append((f"t::{path_id}-rejection", path_id, "rejection"))
        if spec.needs_race_test:
            collected.append((f"t::{path_id}-race", path_id, "race"))
    return collected


def test_full_coverage_is_clean():
    assert path_coverage_problems(PATHS, _full_coverage()) == []


@pytest.mark.parametrize("path_id", sorted(p for p, s in PATHS.items() if s.needs_race_test))
def test_a_lock_path_without_a_race_test_is_reported(path_id):
    collected = [c for c in _full_coverage() if c[1:] != (path_id, "race")]
    problems = race_problems(PATHS, collected)
    assert (
        len(problems) == 1
        and f"path {path_id}" in problems[0]
        and "no collected race test" in problems[0]
    )


def test_a_path_without_a_rejection_test_is_reported():
    collected = [c for c in _full_coverage() if c[1:] != ("15f", "rejection")]
    assert any(
        "path 15f" in p and "rejection test" in p for p in path_coverage_problems(PATHS, collected)
    )


def test_a_test_tagged_with_an_unregistered_path_is_reported():
    collected = [*_full_coverage(), ("t::stray", "9999", "rejection")]
    assert any("unregistered path 9999" in p for p in path_coverage_problems(PATHS, collected))


def test_a_test_tagged_with_an_unknown_kind_is_reported():
    collected = [*_full_coverage(), ("t::odd", "13", "stress")]
    assert any("unknown kind" in p for p in path_coverage_problems(PATHS, collected))


def test_a_race_marker_alone_does_not_satisfy_the_rejection_requirement():
    collected = [c for c in _full_coverage() if c[1:] != ("13", "rejection")]
    assert any(
        "path 13" in p and "rejection" in p for p in path_coverage_problems(PATHS, collected)
    )
