"""Datasets, run creation and pinning, manifests and membership, and the run lifecycle.

WAVE-04-ACCEPTANCE §7, §2.3 (revision 2.12), §18; paths 84, 86, 87, 97, 119–123, 136, 137, 210–212;
criteria C-1, C-2, C-5, C-6, C-17, C-18, C-20, C-21, C-22, C-23. Refusals name what fired;
acceptances count what they left.
"""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

import psycopg
import pytest

from app.detector.worker import DetectorConfig, consume_batch
from tests.integration.g3a.test_0008_derivation_layer import _derivation
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.support import evaluation as ev
from tests.support import explain as x
from tests.support import rows
from tests.support.db import connect
from tests.support.race import Worker, wait_until_blocked

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "REP-03", level="foundation"),
]

CHECK, FK, UNIQUE = (
    psycopg.errors.CheckViolation,
    psycopg.errors.ForeignKeyViolation,
    psycopg.errors.UniqueViolation,
)
STATE = psycopg.errors.ObjectNotInPrerequisiteState


@pytest.fixture
def world(fresh_db):
    return fresh_db, ev.world(fresh_db)


def _sealed_inputs(conn, discrepancy: int) -> tuple[int, int, int]:
    """(session, complete derivation, transform version) behind a real discrepancy."""
    return conn.execute(
        "SELECT sd.session_id, sd.id, sd.transform_version FROM discrepancies d "
        "JOIN detector_scopes s ON s.id = d.scope_id JOIN session_derivations sd ON sd.id = s.derivation_id "
        "WHERE d.id = %s",
        (discrepancy,),
    ).fetchone()


def _open_run(conn, analyst: int, dataset: int) -> int:
    """A queued run with an OPEN manifest, written by the owner for membership tests."""
    run = conn.execute(
        "INSERT INTO backtest_runs (requested_by, dataset_id, state, requested_at, cutoff_at, "
        "detector_method, threshold_ref, metric_method) "
        "VALUES (%s, %s, 'queued', now(), now(), 'd', 't', 'm') RETURNING id",
        (analyst, dataset),
    ).fetchone()[0]
    conn.execute("INSERT INTO run_input_manifests (run_id) VALUES (%s)", (run,))
    return run


# a direct case row, its episode revision taken from the discrepancy as the procedure does
CASE_FROM_DISCREPANCY = (
    "INSERT INTO eval_cases (dataset_id, case_key, discrepancy_id, reference, rationale, "
    "evidence_ref, labelled_at, labeller_id, case_version, episode_id, episode_revision) "
    "SELECT %s, {key}, id, {reference}, 'r', 'e', now(), %s, 'v1', episode_id, episode_revision "
    "FROM discrepancies WHERE id = %s"
)

MEMBER = (
    "INSERT INTO run_input_sessions (run_id, session_id, derivation_id, transform_version, "
    "is_sealed, is_complete) VALUES (%s, %s, %s, %s, true, true)"
)


# --- datasets (B21, C-5, C-6, C-22) ------------------------------------------------------------------


@pytest.mark.path("210", "rejection")
def test_a_case_is_keyed_by_its_discrepancy(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        draft = ev.dataset(conn, w["analyst"], [ev.case(w["discrepancies"][0])], freeze=False)
        x.refuses(
            conn,
            CHECK,
            "eval_cases_key_is_the_discrepancy",
            CASE_FROM_DISCREPANCY.format(key="'not-it'", reference="'unresolved'"),
            (draft, w["analyst"], w["discrepancies"][1]),
        )
        x.refuses(
            conn,
            CHECK,
            "eval_cases_reference_check",
            CASE_FROM_DISCREPANCY.format(key="id::text", reference="'vibes'"),
            (draft, w["analyst"], w["discrepancies"][1]),
        )
        row = conn.execute(
            "SELECT case_key, reference, rationale, evidence_ref, labeller_id, case_version "
            "FROM eval_cases WHERE dataset_id = %s",
            (draft,),
        ).fetchall()
        assert row == [
            (
                str(w["discrepancies"][0]),
                "stale_pricing",
                "fixture label",
                f"fixture:{w['discrepancies'][0]}",
                w["analyst"],
                "v1",
            )
        ]


def _same_revision_pair(url: str) -> tuple[int, int]:
    """Two discrepancies of ONE episode revision: the same gap seen twice in one scope."""
    at = ev.T_EARLY
    quotes = [
        (0, Decimal(".70"), None, at),
        (1, Decimal(".50"), None, at),
        (0, Decimal(".70"), None, at + timedelta(seconds=30)),
        (1, Decimal(".50"), None, at + timedelta(seconds=30)),
    ]
    derivation, _ = _backlog_history(url, quotes)
    scope = consume_batch(url, DetectorConfig("eval-pair", derivation, batch_size=10))["scope_id"]
    with connect(url, autocommit=True) as conn:
        conn.execute(
            "UPDATE session_derivations SET state = 'complete', settled_at = %s WHERE id = %s",
            (at, derivation),
        )
        pairs = conn.execute(
            "SELECT array_agg(id ORDER BY seq) FROM discrepancies WHERE scope_id = %s "
            "GROUP BY episode_id, episode_revision HAVING count(*) >= 2",
            (scope,),
        ).fetchall()
    assert pairs, "the fixture must put two discrepancies in one episode revision"
    first, second, *_ = pairs[0][0]
    return first, second


def test_a_case_carries_its_discrepancys_episode_revision_and_cannot_forge_it(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        draft = ev.dataset(conn, w["analyst"], [ev.case(w["discrepancies"][0])], freeze=False)
        stored, actual = conn.execute(
            "SELECT (c.episode_id, c.episode_revision)::text, (d.episode_id, d.episode_revision)::text "
            "FROM eval_cases c JOIN discrepancies d ON d.id = c.discrepancy_id "
            "WHERE c.dataset_id = %s",
            (draft,),
        ).fetchone()
        assert stored == actual  # resolved from the discrepancy, never supplied by the caller
        x.refuses(
            conn,
            FK,
            "eval_cases_episode_provenance",
            "INSERT INTO eval_cases (dataset_id, case_key, discrepancy_id, reference, rationale, "
            "evidence_ref, labelled_at, labeller_id, case_version, episode_id, episode_revision) "
            "SELECT %s, id::text, id, 'unresolved', 'r', 'e', now(), %s, 'v1', episode_id, "
            "episode_revision + 1 FROM discrepancies WHERE id = %s",
            (draft, w["analyst"], w["discrepancies"][1]),
        )


def test_two_cases_of_one_episode_revision_are_refused_before_any_run_exists(fresh_db):
    first, second = _same_revision_pair(fresh_db)
    with connect(fresh_db, autocommit=True) as conn:
        analyst = x.human(conn, privileged=True)
        x.refuses(
            conn,
            UNIQUE,
            "eval_cases_one_case_per_episode_revision",
            "SELECT create_eval_dataset('pair', %s, 'manual-label-v1', %s::jsonb)",
            (analyst, json.dumps([ev.case(first), ev.case(second)])),
        )
        assert ev.count(conn, "eval_datasets") == 0  # refused whole: no draft is left behind
        assert ev.count(conn, "backtest_runs") == 0
        ev.dataset(conn, analyst, [ev.case(first)])  # either one alone is a valid dataset


@pytest.mark.path("212", "rejection")
def test_c22_freezing_digests_the_ordered_cases_once(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        cases = [ev.case(i) for i in reversed(w["discrepancies"])]
        draft = ev.dataset(conn, w["analyst"], cases, freeze=False)
        x.refuses(
            conn, CHECK, "not the 1 that were shown", "SELECT freeze_eval_dataset(%s, 1)", (draft,)
        )
        digest = conn.execute("SELECT freeze_eval_dataset(%s, 2)", (draft,)).fetchone()[0]
        x.refuses(conn, UNIQUE, "already frozen", "SELECT freeze_eval_dataset(%s, 2)", (draft,))
        expected = conn.execute(
            "SELECT sha256(convert_to(string_agg(case_key || ':' || reference || ':' || case_version "
            "|| ':' || evidence_ref, ',' ORDER BY discrepancy_id), 'UTF8')) FROM eval_cases "
            "WHERE dataset_id = %s",
            (draft,),
        ).fetchone()[0]
        assert bytes(digest) == bytes(expected)
        assert conn.execute(
            "SELECT state, frozen_at IS NOT NULL FROM eval_datasets WHERE id = %s", (draft,)
        ).fetchone() == ("frozen", True)


@pytest.mark.path("86", "rejection")
@pytest.mark.path("87", "rejection")
@pytest.mark.req("BR-09", level="foundation")
def test_c5_a_frozen_dataset_and_its_cases_are_immutable(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        frozen = w["dataset"]
        key = str(w["discrepancies"][0])
        x.refuses(
            conn,
            STATE,
            "is frozen: its cases may not change",
            "UPDATE eval_cases SET rationale = 'x' WHERE dataset_id = %s",
            (frozen,),
        )
        x.refuses(
            conn,
            STATE,
            "is frozen: its cases may not change",
            "DELETE FROM eval_cases WHERE dataset_id = %s AND case_key = %s",
            (frozen, key),
        )
        x.refuses(
            conn,
            STATE,
            "is frozen: its cases may not change",
            "INSERT INTO eval_cases SELECT %s, 'k', discrepancy_id, reference, rationale, "
            "evidence_ref, labelled_at, labeller_id, case_version FROM eval_cases "
            "WHERE dataset_id = %s LIMIT 1",
            (frozen, frozen),
        )
        x.refuses(
            conn,
            STATE,
            "is frozen and may not be updated",
            "UPDATE eval_datasets SET state = 'draft', frozen_at = NULL, manifest_sha256 = NULL "
            "WHERE id = %s",
            (frozen,),
        )
        x.refuses(
            conn, STATE, "may not be deleted", "DELETE FROM eval_datasets WHERE id = %s", (frozen,)
        )
        draft = ev.dataset(conn, w["analyst"], [ev.case(w["discrepancies"][0])], freeze=False)
        conn.execute("UPDATE eval_cases SET rationale = 'revised' WHERE dataset_id = %s", (draft,))
        assert ev.count(conn, "eval_cases", "dataset_id = %s", (frozen,)) == 2


@pytest.mark.path("86", "race")
@pytest.mark.path("212", "race")
def test_race_a_case_added_while_freezing_waits_and_is_refused(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        draft = ev.dataset(conn, w["analyst"], [ev.case(w["discrepancies"][0])], freeze=False)
    freeze = Worker(url, "SELECT freeze_eval_dataset(%s, 1)", (draft,)).run_now()
    add = Worker(
        url,
        "INSERT INTO eval_cases (dataset_id, case_key, discrepancy_id, reference, rationale, "
        "evidence_ref, labelled_at, labeller_id, case_version) "
        "VALUES (%s, %s, %s, 'unresolved', 'r', 'e', now(), %s, 'v1')",
        (draft, str(w["discrepancies"][1]), w["discrepancies"][1], w["analyst"]),
    ).start()
    again = Worker(url, "SELECT freeze_eval_dataset(%s, 1)", (draft,)).start()
    wait_until_blocked(url, add.pid)
    wait_until_blocked(url, again.pid)
    freeze.commit()
    for worker in (add, again):
        worker.join()
        worker.rollback()
        worker.close()
    freeze.close()
    assert isinstance(add.error, STATE) and "is frozen" in str(add.error)
    assert isinstance(again.error, UNIQUE) and "already frozen" in str(again.error)
    with connect(url, autocommit=True) as conn:
        assert ev.count(conn, "eval_cases", "dataset_id = %s", (draft,)) == 1


# --- run creation and pinning (C-1, C-2, C-21, C-23) -------------------------------------------------


@pytest.mark.path("211", "rejection")
@pytest.mark.req("PROC-06", level="foundation")
def test_c23_a_run_needs_a_frozen_non_empty_dataset_of_sealed_complete_inputs(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        draft = ev.dataset(conn, w["analyst"], [ev.case(w["discrepancies"][0])], freeze=False)
        x.refuses(
            conn,
            CHECK,
            "is not frozen",
            "SELECT create_backtest_run(%s, %s, NULL, 'd', 't', 'm')",
            (w["analyst"], draft),
        )
        x.refuses(
            conn,
            FK,
            "backtest_runs_dataset_id_dataset_frozen_fkey",
            "INSERT INTO backtest_runs (requested_by, dataset_id, state, requested_at, cutoff_at, "
            "detector_method, threshold_ref, metric_method) "
            "VALUES (%s, %s, 'queued', now(), now(), 'd', 't', 'm')",
            (w["analyst"], draft),
        )
        empty = conn.execute(
            "INSERT INTO eval_datasets (slug, state, created_by, created_at, frozen_at, manifest_sha256, "
            "case_method) VALUES ('empty', 'frozen', %s, now(), now(), %s, 'm') RETURNING id",
            (w["analyst"], x.sha(b"e")),
        ).fetchone()[0]
        x.refuses(
            conn,
            CHECK,
            "has no cases",
            "SELECT create_backtest_run(%s, %s, NULL, 'd', 't', 'm')",
            (w["analyst"], empty),
        )
        assert ev.count(conn, "backtest_runs") == 1  # only the world's run


@pytest.mark.req("PROC-06", level="foundation")
def test_c23_a_case_without_a_complete_derivation_is_refused_before_any_work(fresh_db):
    ids = ev.discrepancies(fresh_db, times=(ev.T_EARLY,))
    with connect(fresh_db, autocommit=True) as conn:
        analyst = x.human(conn)
        # a second, building derivation of the same sealed session, re-pointing a scope at it
        session = _sealed_inputs(conn, ids[0])[0]
        building = _derivation(conn, session, version=2)
        scope = conn.execute(
            "INSERT INTO detector_scopes (scope_key, derivation_id, run_id, created_at) "
            "VALUES ('building-scope', %s, NULL, now()) RETURNING id",
            (building,),
        ).fetchone()[0]
        conn.execute(
            "SET session_replication_role = replica"  # fixture only: a discrepancy on that scope
        )
        conn.execute(
            "INSERT INTO discrepancies SELECT nextval('discrepancies_id_seq'), %s, seq, event_id, "
            "canonical_outcome_id, statistic, detector_method, threshold_ref, screening_label, "
            "detected_at, is_live, episode_id, episode_revision, observed_at FROM discrepancies "
            "WHERE id = %s",
            (scope, ids[0]),
        )
        conn.execute("SET session_replication_role = origin")
        orphan = conn.execute("SELECT max(id) FROM discrepancies").fetchone()[0]
        did = ev.dataset(conn, analyst, [ev.case(orphan)])
        x.refuses(
            conn,
            CHECK,
            "has no sealed session with a complete derivation",
            "SELECT create_backtest_run(%s, %s, NULL, 'd', 't', 'm')",
            (analyst, did),
        )
        assert ev.count(conn, "backtest_runs") == 0


@pytest.mark.req("REP-03", level="foundation")
def test_c2_c21_a_run_is_pinned_at_creation_and_reproducible(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        run = w["run"]
        detected = conn.execute(
            "SELECT max(detected_at) FROM discrepancies WHERE id = ANY(%s)", (w["discrepancies"],)
        ).fetchone()[0]
        assert conn.execute(
            "SELECT cutoff_at, detector_method, threshold_ref, metric_method, state "
            "FROM backtest_runs WHERE id = %s",
            (run,),
        ).fetchone() == (detected, "cross-venue-range-v1", "t-ref", "wave4-metrics-v1", "running")
        members = conn.execute(
            "SELECT session_id, derivation_id, transform_version FROM run_input_sessions "
            "WHERE run_id = %s ORDER BY session_id",
            (run,),
        ).fetchall()
        assert members == sorted(_sealed_inputs(conn, d) for d in w["discrepancies"])
        stored = conn.execute(
            "SELECT manifest_sha256 FROM run_input_manifests WHERE run_id = %s AND is_final", (run,)
        ).fetchone()[0]
        again = ev.run(conn, w["analyst"], w["dataset"])  # same frozen dataset, same inputs
        assert (
            conn.execute(
                "SELECT manifest_sha256 FROM run_input_manifests WHERE run_id = %s", (again,)
            ).fetchone()[0]
            == stored
        )
        # C-21: an earlier case is explained at ITS OWN cutoff, before the run's
        early, late = (str(d) for d in w["discrepancies"])
        first = ev.case_job(conn, w, early)
        second = ev.case_job(conn, w, late)
        assert first["cutoff"] < second["cutoff"] == detected
        assert conn.execute(
            "SELECT cutoff_at, run_cutoff_at FROM run_case_inputs WHERE run_id = %s AND case_key = %s",
            (run, early),
        ).fetchone() == (first["cutoff"], detected)


# --- membership and manifests (C-1, C-18, C-20) -----------------------------------------------------


@pytest.mark.path("84", "rejection")
@pytest.mark.path("97", "rejection")
@pytest.mark.req("PROC-06", level="foundation")
def test_c1_membership_needs_a_sealed_session_and_a_complete_derivation(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        run = _open_run(conn, w["analyst"], w["dataset"])
        session, derivation, transform = _sealed_inputs(conn, w["discrepancies"][0])
        building = _derivation(conn, session, version=2)
        x.refuses(
            conn,
            FK,
            "run_input_sessions_derivation_id_is_complete_fkey",
            MEMBER,
            (run, session, building, 1),
        )
        # A complete derivation of an unsealed session cannot arise through the guards (completion
        # needs a sealed session), so the fixture builds one with triggers suspended, as superuser,
        # to show the key refuses it on its own.
        active = rows.new_session(conn, "active")
        conn.execute("SET session_replication_role = replica")
        live = conn.execute(
            "INSERT INTO session_derivations (session_id, derivation_version, mode, mapping_version, "
            "transform_version, state, started_at, settled_at) "
            "VALUES (%s, 1, 'live', 1, 1, 'complete', now(), now()) RETURNING id",
            (active,),
        ).fetchone()[0]
        conn.execute("SET session_replication_role = origin")
        x.refuses(
            conn, FK, "run_input_sessions_session_id_is_sealed_fkey", MEMBER, (run, active, live, 1)
        )
        conn.execute(MEMBER, (run, session, derivation, transform))
        assert ev.count(conn, "run_input_sessions", "run_id = %s", (run,)) == 1


@pytest.mark.path("136", "rejection")
@pytest.mark.path("137", "rejection")
@pytest.mark.path("123", "rejection")
def test_c20_a_final_manifest_freezes_itself_and_its_membership(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        run = w["run"]
        session, derivation, transform = _sealed_inputs(conn, w["discrepancies"][0])
        x.refuses(
            conn,
            STATE,
            "is final: membership may not change",
            MEMBER,
            (run, session, derivation, transform),
        )
        x.refuses(
            conn, STATE, "is final", "DELETE FROM run_input_sessions WHERE run_id = %s", (run,)
        )
        x.refuses(
            conn,
            STATE,
            "is final",
            "UPDATE run_input_sessions SET transform_version = transform_version WHERE run_id = %s",
            (run,),
        )
        open_run = _open_run(conn, w["analyst"], w["dataset"])
        conn.execute(MEMBER, (open_run, session, derivation, transform))
        x.refuses(
            conn,
            STATE,
            "is final",  # moving a row INTO or OUT OF a final manifest
            "UPDATE run_input_sessions SET run_id = %s WHERE run_id = %s",
            (run, open_run),
        )
        x.refuses(
            conn,
            STATE,
            "is final and may not be changed",
            "UPDATE run_input_manifests SET is_final = false, frozen_at = NULL, "
            "manifest_sha256 = NULL WHERE run_id = %s",
            (run,),
        )
        x.refuses(
            conn,
            STATE,
            "is final and may not be deleted",
            "DELETE FROM run_input_manifests WHERE run_id = %s",
            (run,),
        )
        assert ev.count(conn, "run_input_sessions", "run_id = %s", (run,)) == 2


@pytest.mark.path("136", "race")
def test_race_membership_written_while_finalizing_waits_and_is_refused(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        run = _open_run(conn, w["analyst"], w["dataset"])
        session, derivation, transform = _sealed_inputs(conn, w["discrepancies"][0])
        other = _sealed_inputs(conn, w["discrepancies"][1])
        conn.execute(MEMBER, (run, session, derivation, transform))
    finalize = Worker(
        url,
        "UPDATE run_input_manifests SET is_final = true, frozen_at = now(), "
        "manifest_sha256 = sha256('m'::bytea) WHERE run_id = %s",
        (run,),
    ).run_now()
    add = Worker(url, MEMBER, (run, *other)).start()
    wait_until_blocked(url, add.pid)
    finalize.commit()
    add.join()
    add.rollback()
    add.close(), finalize.close()
    assert isinstance(add.error, STATE) and "is final" in str(add.error)
    with connect(url, autocommit=True) as conn:
        assert ev.count(conn, "run_input_sessions", "run_id = %s", (run,)) == 1


# --- the run lifecycle (C-17, C-18) ---------------------------------------------------------------------


@pytest.mark.path("119", "rejection")
@pytest.mark.path("120", "rejection")
def test_c17_only_lifecycle_transitions_and_running_needs_a_final_manifest(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        run = _open_run(conn, w["analyst"], w["dataset"])
        x.refuses(
            conn, STATE, "without a final input manifest", "SELECT start_backtest_run(%s)", (run,)
        )
        x.refuses(
            conn,
            STATE,
            "illegal run transition queued -> completed",
            "UPDATE backtest_runs SET state = 'completed', settled_at = now() WHERE id = %s",
            (run,),
        )
        x.refuses(
            conn,
            STATE,
            "illegal run transition running -> queued",
            "UPDATE backtest_runs SET state = 'queued' WHERE id = %s",
            (w["run"],),
        )
        fresh = ev.run(conn, w["analyst"], w["dataset"])
        conn.execute("SELECT start_backtest_run(%s)", (fresh,))
        assert conn.execute(
            "SELECT state FROM backtest_runs WHERE id = %s", (fresh,)
        ).fetchone() == ("running",)


@pytest.mark.path("119", "race")
def test_race_a_start_waiting_on_finalization_proceeds_once_final(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        run = _open_run(conn, w["analyst"], w["dataset"])
    finalize = Worker(
        url,
        "UPDATE run_input_manifests SET is_final = true, frozen_at = now(), "
        "manifest_sha256 = sha256('m'::bytea) WHERE run_id = %s",
        (run,),
    ).run_now()
    start = Worker(url, "SELECT start_backtest_run(%s)", (run,)).start()
    wait_until_blocked(url, start.pid)
    finalize.commit()
    start.join()
    start.commit()
    start.close(), finalize.close()
    assert start.error is None
    with connect(url, autocommit=True) as conn:
        assert conn.execute("SELECT state FROM backtest_runs WHERE id = %s", (run,)).fetchone() == (
            "running",
        )


@pytest.mark.path("121", "rejection")
@pytest.mark.path("122", "rejection")
@pytest.mark.req("PROC-02", level="foundation")
def test_c17_terminal_runs_are_frozen_and_only_disposable_runs_are_deleted(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        conn.execute("SELECT terminalize_run(%s, %s, 'partial', NULL)", (w["run"], w["capability"]))
        x.refuses(
            conn,
            STATE,
            "is terminal",
            "UPDATE backtest_runs SET note = 'x' WHERE id = %s",
            (w["run"],),
        )
        x.refuses(
            conn, STATE, "terminal run", "DELETE FROM backtest_runs WHERE id = %s", (w["run"],)
        )
        bare = conn.execute(
            "INSERT INTO backtest_runs (requested_by, dataset_id, state, requested_at, cutoff_at, "
            "detector_method, threshold_ref, metric_method) "
            "VALUES (%s, %s, 'queued', now(), now(), 'd', 't', 'm') RETURNING id",
            (w["analyst"], w["dataset"]),
        ).fetchone()[0]
        x.refuses(
            conn, STATE, "is not disposable", "DELETE FROM backtest_runs WHERE id = %s", (bare,)
        )
        conn.execute("UPDATE backtest_runs SET disposable = true WHERE id = %s", (bare,))
        conn.execute("DELETE FROM backtest_runs WHERE id = %s", (bare,))
        assert ev.count(conn, "backtest_runs", "id = %s", (bare,)) == 0
        assert ev.count(conn, "backtest_runs", "id = %s", (w["run"],)) == 1
