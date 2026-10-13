"""Leases, capability authority, fences, case identity, terminalization and the global lock order.

WAVE-04-ACCEPTANCE §7.1a, §7.1b, §18; paths 85, 91, 98–102, 112–118, 131–135, 144–149, 156–159,
199–205; criteria A-24b, A-28, A-29, A-30, A-47, A-48, C-3, C-11–C-16, C-19. Every lock-guarded
path also has a two-connection test in which the second writer waits on the first's lock.
"""

from __future__ import annotations

import re

import psycopg
import pytest

from app.models.sql_script import split_statements
from tests.support import evaluation as ev
from tests.support import explain as x
from tests.support import record_ddl
from tests.support.db import connect
from tests.support.race import Worker, wait_until_blocked

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("PROC-02", "REP-03", "RES-01", level="foundation"),
]

CHECK, FK, UNIQUE = (
    psycopg.errors.CheckViolation,
    psycopg.errors.ForeignKeyViolation,
    psycopg.errors.UniqueViolation,
)
STATE = psycopg.errors.ObjectNotInPrerequisiteState
DENIED = psycopg.errors.InsufficientPrivilege
APPEND = psycopg.errors.RestrictViolation
GUESS = "ab" * 32


@pytest.fixture
def world(fresh_db):
    return fresh_db, ev.world(fresh_db)


@pytest.fixture
def recovered(fresh_db):
    """A world whose epoch-1 worker bound the early case, then lost its lease to epoch 2."""
    w = ev.world(fresh_db, ttl="2 seconds")
    with connect(fresh_db, autocommit=True) as conn:
        early, late = (str(d) for d in w["discrepancies"])
        bound = ev.case_job(conn, w, early)
        conn.execute(
            "SELECT transition_explanation_job(%s, %s, 'running', NULL)",
            (bound["job"], w["capability"]),
        )
        attempt = conn.execute(
            "SELECT begin_attempt(%s, %s, 'a', 'd', %s, %s, 4096, 256, '1 hour')",
            (bound["job"], w["capability"], x.sha(b"r"), x.PRICE_REF),
        ).fetchone()[0]
        new_capability = ev.recover(conn, w)
    return fresh_db, {
        **w,
        "old": w["capability"],
        "capability": new_capability,
        "early": early,
        "late": late,
        "bound": bound,
        "attempt": attempt,
    }


# --- leases (A-30, C-11) ----------------------------------------------------------------------------------


@pytest.mark.path("156", "rejection")
def test_a30_a_lease_needs_a_running_run_and_there_is_one_at_a_time(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        queued = ev.run(conn, w["analyst"], w["dataset"])
        x.refuses(
            conn,
            STATE,
            f"run {queued} is queued, not running",
            "SELECT acquire_run_lease(%s, 'w', '1 hour')",
            (queued,),
        )
        x.refuses(
            conn,
            STATE,
            "already has a live lease",
            "SELECT acquire_run_lease(%s, 'w', '1 hour')",
            (w["run"],),
        )
        conn.execute("SELECT terminalize_run(%s, %s, 'partial', NULL)", (w["run"], w["capability"]))
        x.refuses(
            conn,
            STATE,
            "is partial, not running",
            "SELECT acquire_run_lease(%s, 'w', '1 hour')",
            (w["run"],),
        )
        assert re.fullmatch(r"[0-9a-f]{64}", w["capability"])
        assert ev.count(conn, "run_leases", "run_id = %s", (w["run"],)) == 1


@pytest.mark.path("98", "rejection")
@pytest.mark.path("91", "rejection")
@pytest.mark.path("99", "rejection")
def test_c11_leases_are_append_only_with_one_current(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        x.refuses(
            conn,
            UNIQUE,
            "uq_current_run_lease",
            "INSERT INTO run_leases (run_id, epoch, owner_label, capability_sha256, acquired_at, "
            "expires_at) VALUES (%s, 2, 'x', %s, now(), now() + interval '1 hour')",
            (w["run"], x.sha(b"x")),
        )
        x.refuses(
            conn,
            APPEND,
            "DELETE is not permitted",
            "DELETE FROM run_leases WHERE run_id = %s",
            (w["run"],),
        )
        x.refuses(
            conn,
            APPEND,
            "identity is immutable",
            "UPDATE run_leases SET owner_label = 'other' WHERE run_id = %s",
            (w["run"],),
        )
        conn.execute("SELECT terminalize_run(%s, %s, 'partial', NULL)", (w["run"], w["capability"]))
        x.refuses(
            conn,
            APPEND,
            "already superseded",
            "UPDATE run_leases SET superseded_at = now() WHERE run_id = %s",
            (w["run"],),
        )
        assert (
            ev.count(conn, "run_leases", "run_id = %s AND superseded_at IS NOT NULL", (w["run"],))
            == 1
        )


@pytest.mark.path("156", "race")
def test_race_two_acquisitions_serialise_on_the_run(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        other = ev.run(conn, w["analyst"], w["dataset"])
        conn.execute("SELECT start_backtest_run(%s)", (other,))
    first = Worker(url, "SELECT acquire_run_lease(%s, 'a', '1 hour')", (other,)).run_now()
    second = Worker(url, "SELECT acquire_run_lease(%s, 'b', '1 hour')", (other,)).start()
    wait_until_blocked(url, second.pid)
    first.commit()
    second.join()
    second.rollback()
    first.close(), second.close()
    assert first.error is None
    assert isinstance(second.error, STATE) and "already has a live lease" in str(second.error)


# --- capability authority (A-28, A-24b) ------------------------------------------------------------------


@pytest.mark.path("147", "rejection")
@pytest.mark.path("135", "rejection")
@pytest.mark.path("148", "rejection")
def test_a28_only_the_current_capability_holder_writes(recovered):
    url, w = recovered
    with connect(url, autocommit=True) as conn:
        call = "SELECT record_case_result(%s, %s, %s, 'stale_pricing')"
        for capability in (
            GUESS,
            None,
            "not-hex",
            w["old"],
        ):  # guessed, absent, malformed, superseded
            x.refuses(
                conn, DENIED, "capability does not match", call, (w["run"], capability, w["early"])
            )
        conn.execute(call, (w["run"], w["capability"], w["early"]))
        assert conn.execute(
            "SELECT epoch FROM run_case_results WHERE run_id = %s AND case_key = %s",
            (w["run"], w["early"]),
        ).fetchone() == (2,)
        assert conn.execute(  # the epoch-1 case input survives recovery, citing epoch 1
            "SELECT epoch FROM run_case_inputs WHERE run_id = %s AND case_key = %s",
            (w["run"], w["early"]),
        ).fetchone() == (1,)


@pytest.mark.path("131", "rejection")
@pytest.mark.path("132", "rejection")
@pytest.mark.path("133", "rejection")
@pytest.mark.path("134", "rejection")
@pytest.mark.req("RES-01", level="foundation")
def test_a24b_every_spend_step_of_a_job_from_a_lost_epoch_is_fenced(recovered):
    url, w = recovered
    job, attempt = w["bound"]["job"], w["attempt"]
    fenced = f"bound to run {w['run']} epoch 1, current lease 2"
    with connect(url, autocommit=True) as conn:
        x.refuses(
            conn,
            STATE,
            fenced + r" \(explanation_attempts\)",
            "INSERT INTO explanation_attempts SELECT job_id, 2, stage, started_at, provider, "
            "model_id, deployment_id, schema_ref, prompt_ref, request_sha256, price_ref, "
            "input_cents_per_mtok, output_cents_per_mtok, packet_sha256, tokenizer_ref, "
            "input_tokens_counted, input_margin_tokens, max_tokens, reserved_cents "
            "FROM explanation_attempts WHERE job_id = %s",
            (job,),
        )
        x.refuses(
            conn,
            STATE,
            fenced + r" \(budget_reservations\)",
            "INSERT INTO budget_reservations (job_id, attempt_no, system_budget_ref, "
            "account_budget_ref, amount_cents, reserved_at, expires_at) SELECT job_id, attempt_no, "
            "system_budget_ref, account_budget_ref, amount_cents, now(), now() + interval '1 hour' "
            "FROM budget_reservations WHERE job_id = %s",
            (job,),
        )
        x.refuses(
            conn,
            STATE,
            fenced + r" \(explanation_attempt_results\)",
            "INSERT INTO explanation_attempt_results (job_id, attempt_no, finished_at, outcome, "
            "price_ref, input_cents_per_mtok, output_cents_per_mtok, max_tokens, reserved_cents) "
            "SELECT job_id, attempt_no, now(), 'timeout', price_ref, input_cents_per_mtok, "
            "output_cents_per_mtok, max_tokens, reserved_cents FROM explanation_attempts "
            "WHERE job_id = %s",
            (job,),
        )
        x.refuses(
            conn,
            STATE,
            fenced + r" \(budget_reservation_settlements\)",
            "INSERT INTO budget_reservation_settlements (reservation_id, amount_cents, job_id, "
            "attempt_no, disposition, ledger_charge_cents, settled_at) SELECT id, amount_cents, "
            "job_id, attempt_no, 'reclaimed', amount_cents, now() FROM budget_reservations "
            "WHERE job_id = %s",
            (job,),
        )
        x.refuses(
            conn,
            STATE,
            fenced + r" \(explanation_jobs\)",
            "UPDATE explanation_jobs SET state = 'failed', settled_at = now() WHERE id = %s",
            (job,),
        )
        # through the procedures, even the current holder cannot spend on a stale-epoch job
        x.refuses(
            conn,
            DENIED,
            "bound to stale epoch 1",
            "SELECT settle_attempt(%s, %s, %s, 'timeout', NULL, 1, 'x', NULL, NULL, NULL)",
            (job, attempt, w["capability"]),
        )
        assert ev.count(conn, "explanation_attempt_results", "job_id = %s", (job,)) == 0
        # the current holder's own job, under the current epoch, proceeds
        fresh = ev.case_job(conn, w, w["late"])
        conn.execute(
            "SELECT transition_explanation_job(%s, %s, 'running', NULL)",
            (fresh["job"], w["capability"]),
        )
        assert conn.execute(
            "SELECT epoch, state FROM explanation_jobs WHERE id = %s", (fresh["job"],)
        ).fetchone() == (2, "running")


@pytest.mark.path("116", "rejection")
@pytest.mark.path("117", "rejection")
@pytest.mark.path("100", "rejection")
def test_c16_case_inputs_results_jobs_and_aggregates_refuse_a_stale_epoch(recovered):
    url, w = recovered
    with connect(url, autocommit=True) as conn:
        stale = "stale lease epoch 1"
        x.refuses(
            conn,
            STATE,
            stale,
            "INSERT INTO run_case_results (run_id, case_key, explanation_job_id, "
            "evidence_snapshot_id, epoch, outcome_class, computed_at) "
            "SELECT run_id, case_key, explanation_job_id, evidence_snapshot_id, 1, 'unresolved', "
            "now() FROM run_case_inputs WHERE run_id = %s",
            (w["run"],),
        )
        x.refuses(
            conn,
            STATE,
            stale,
            "INSERT INTO backtest_results (run_id, metric, epoch, numerator, denominator, value, "
            "method_version, computed_at) VALUES (%s, 'coverage', 1, 1, 2, 0.5, 'm', now())",
            (w["run"],),
        )
        x.refuses(
            conn,
            STATE,
            stale,
            "INSERT INTO explanation_jobs (episode_id, episode_revision, requested_by, run_id, "
            "run_cutoff_at, epoch, state, cutoff_at, system_budget_ref, account_budget_ref, "
            "prompt_ref, model_ref, schema_ref, created_at) SELECT episode_id, episode_revision, "
            "requested_by, run_id, run_cutoff_at, 1, 'queued', cutoff_at, system_budget_ref, "
            "account_budget_ref, prompt_ref, model_ref, schema_ref, now() FROM explanation_jobs "
            "WHERE id = %s",
            (w["bound"]["job"],),
        )
        x.refuses(
            conn,
            STATE,
            stale,
            "INSERT INTO run_case_inputs SELECT run_id, dataset_id, %s, evidence_snapshot_id, "
            "cutoff_at, run_cutoff_at, explanation_job_id, 1, now() FROM run_case_inputs "
            "WHERE run_id = %s",
            (w["late"], w["run"]),
        )
        conn.execute(
            "SELECT record_backtest_result(%s, %s, 'coverage', 1, 2, 0.5, 'wave4-metrics-v1')",
            (w["run"], w["capability"]),
        )
        assert conn.execute(
            "SELECT epoch FROM backtest_results WHERE run_id = %s", (w["run"],)
        ).fetchone() == (2,)


@pytest.mark.path("100", "race")
@pytest.mark.path("116", "race")
@pytest.mark.path("117", "race")
@pytest.mark.path("131", "race")
@pytest.mark.path("132", "race")
@pytest.mark.path("133", "race")
@pytest.mark.path("134", "race")
@pytest.mark.path("135", "race")
@pytest.mark.path("147", "race")
@pytest.mark.path("148", "race")
def test_race_writes_waiting_on_a_recovery_are_refused_once_it_commits(fresh_db):
    w = ev.world(fresh_db, ttl="2 seconds")
    with connect(fresh_db, autocommit=True) as conn:
        early = str(w["discrepancies"][0])
        bound = ev.case_job(conn, w, early)
        conn.execute(
            "SELECT transition_explanation_job(%s, %s, 'running', NULL)",
            (bound["job"], w["capability"]),
        )
        conn.execute("SELECT pg_sleep(2.1)")
    recovery = Worker(
        fresh_db, "SELECT acquire_run_lease(%s, 'r', '1 hour')", (w["run"],)
    ).run_now()
    assert recovery.error is None
    writers = [
        Worker(
            fresh_db,
            "SELECT record_case_result(%s, %s, %s, 'unresolved')",
            (w["run"], w["capability"], early),
        ),
        Worker(
            fresh_db,
            "INSERT INTO backtest_results (run_id, metric, epoch, numerator, denominator, "
            "value, method_version, computed_at) VALUES (%s, 'm', 1, 1, 1, 1, 'm', now())",
            (w["run"],),
        ),
        Worker(
            fresh_db,
            "UPDATE explanation_jobs SET state = 'failed', settled_at = now() WHERE id = %s",
            (bound["job"],),
        ),
    ]
    for writer in writers:
        writer.start()
        wait_until_blocked(fresh_db, writer.pid)
    recovery.commit()
    for writer in writers:
        writer.join()
        writer.rollback()
        writer.close()
    recovery.close()
    # the waiter re-reads the lease row it waited on, now superseded; the new lease is outside its
    # statement snapshot, so it fails closed as leaseless rather than ever writing under epoch 1
    assert isinstance(writers[0].error, DENIED) and "holds no current lease" in str(
        writers[0].error
    )
    assert isinstance(writers[1].error, STATE) and "holds no current lease" in str(writers[1].error)
    assert isinstance(writers[2].error, STATE) and "epoch 1, current lease <NULL>" in str(
        writers[2].error
    )


# --- the four-column case identity (C-13, C-15, C-19, path 102) ------------------------------------------


@pytest.mark.path("112", "rejection")
@pytest.mark.path("113", "rejection")
@pytest.mark.path("114", "rejection")
@pytest.mark.path("115", "rejection")
@pytest.mark.path("102", "rejection")
def test_c15_a_case_binds_this_runs_job_its_bound_snapshot_and_its_own_cutoff(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        early, late = (str(d) for d in w["discrepancies"])
        mine = ev.case_job(conn, w, early)
        other_run = ev.run(conn, w["analyst"], w["dataset"])
        other = {**w, "run": other_run, "capability": ev.lease(conn, other_run)}
        theirs = ev.case_job(conn, other, late)
        insert = (
            "INSERT INTO run_case_inputs (run_id, dataset_id, case_key, evidence_snapshot_id, "
            "cutoff_at, run_cutoff_at, explanation_job_id, epoch, bound_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, 1, now())"
        )
        run_cutoff = conn.execute(
            "SELECT cutoff_at FROM backtest_runs WHERE id = %s", (w["run"],)
        ).fetchone()[0]
        x.refuses(
            conn,
            FK,
            "run_case_inputs_explanation_job_id_run_id_fkey",
            insert,
            (
                w["run"],
                w["dataset"],
                late,
                theirs["snapshot"],
                theirs["cutoff"],
                run_cutoff,
                theirs["job"],
            ),
        )
        x.refuses(
            conn,
            UNIQUE,
            "run_case_inputs_run_id_explanation_job_id_key",
            insert,
            (
                w["run"],
                w["dataset"],
                late,
                mine["snapshot"],
                mine["cutoff"],
                run_cutoff,
                mine["job"],
            ),
        )
        x.refuses(
            conn,
            CHECK,
            "run_case_inputs_within_run_cutoff",
            insert,
            (w["run"], w["dataset"], late, mine["snapshot"], "2099-01-01", run_cutoff, mine["job"]),
        )
        # a snapshot other than the job's bound one, and a cutoff other than the snapshot's
        loose = x.snapshot(
            conn,
            [x.evidence_item(conn, observed="2000-01-01")[0]],
            cutoff=mine["cutoff"].isoformat(),
        )
        late_job = conn.execute(
            "SELECT create_run_explanation_job(%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                w["run"],
                w["capability"],
                late,
                x.SYSTEM_REF,
                w["account_ref"],
                x.REFS["prompt_ref"],
                x.REFS["model_ref"],
                x.REFS["schema_ref"],
            ),
        ).fetchone()[0]
        late_cutoff = conn.execute(
            "SELECT cutoff_at FROM explanation_jobs WHERE id = %s", (late_job,)
        ).fetchone()[0]
        bound_late = x.snapshot(
            conn, [x.evidence_item(conn, observed="2000-01-01")[0]], cutoff=late_cutoff.isoformat()
        )
        conn.execute(
            "SELECT bind_job_evidence(%s, %s, %s, %s)",
            (late_job, bound_late, x.packet(conn), w["capability"]),
        )
        x.refuses(
            conn,
            FK,
            "run_case_inputs_explanation_job_id_evidence_snapshot_id_fkey",
            insert,
            (w["run"], w["dataset"], late, loose, mine["cutoff"], run_cutoff, late_job),
        )
        x.refuses(
            conn,
            FK,
            "run_case_inputs_evidence_snapshot_id_cutoff_at_fkey",
            insert,
            (w["run"], w["dataset"], late, bound_late, mine["cutoff"], run_cutoff, late_job),
        )
        x.refuses(
            conn,
            FK,
            "run_case_results_run_id_case_key_explanation_job_id_eviden_fkey",
            "INSERT INTO run_case_results (run_id, case_key, explanation_job_id, "
            "evidence_snapshot_id, epoch, outcome_class, computed_at) "
            "VALUES (%s, %s, %s, %s, 1, 'unresolved', now())",
            (w["run"], early, mine["job"], loose),
        )
        conn.execute(
            "SELECT bind_case(%s, %s, %s, %s)", (w["run"], w["capability"], late, late_job)
        )
        assert ev.count(conn, "run_case_inputs", "run_id = %s", (w["run"],)) == 2


@pytest.mark.path("118", "rejection")
def test_c19_a_jobs_run_cutoff_is_its_runs(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        bound = ev.case_job(conn, w, str(w["discrepancies"][0]))
        episode, revision = x.episode_revision(conn)
        x.refuses(
            conn,
            FK,
            "explanation_jobs_run_cutoff_fkey",
            "INSERT INTO explanation_jobs (episode_id, episode_revision, requested_by, run_id, "
            "run_cutoff_at, epoch, state, cutoff_at, system_budget_ref, account_budget_ref, "
            "prompt_ref, model_ref, schema_ref, created_at) SELECT %s, %s, requested_by, "
            "run_id, run_cutoff_at + interval '1 day', epoch, 'queued', cutoff_at, "
            "system_budget_ref, account_budget_ref, prompt_ref, model_ref, schema_ref, now() "
            "FROM explanation_jobs WHERE id = %s",
            (episode, revision, bound["job"]),
        )
        assert ev.count(conn, "explanation_jobs", "run_id = %s", (w["run"],)) == 1


@pytest.mark.path("101", "rejection")
@pytest.mark.req("OUT-03", level="foundation")
def test_c12_a_metric_without_a_denominator_is_unavailable_never_zero(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        call = "SELECT record_backtest_result(%s, %s, %s, %s, %s, %s, 'wave4-metrics-v1')"
        x.refuses(
            conn,
            CHECK,
            "backtest_results_unavailable_when_no_denominator",
            call,
            (w["run"], w["capability"], "accuracy", 0, 0, 0),
        )
        conn.execute(call, (w["run"], w["capability"], "accuracy", 0, 0, None))
        assert conn.execute(
            "SELECT value FROM backtest_results WHERE run_id = %s", (w["run"],)
        ).fetchone() == (None,)


# --- terminalization (A-47, C-3) ------------------------------------------------------------------------


def _settle_all(conn, w, run=None, capability=None):
    run, capability = run or w["run"], capability or w["capability"]
    target = {**w, "run": run, "capability": capability}
    for d in w["discrepancies"]:
        ev.case_job(conn, target, str(d))
        conn.execute(
            "SELECT record_case_result(%s, %s, %s, 'unresolved')", (run, capability, str(d))
        )


@pytest.mark.path("199", "rejection")
@pytest.mark.path("200", "rejection")
@pytest.mark.path("203", "rejection")
@pytest.mark.req("PROC-02", level="foundation")
def test_a47_terminalization_supersedes_the_lease_then_transitions(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        x.refuses(
            conn,
            STATE,
            f"run {w['run']} still holds lease epoch 1",
            "UPDATE backtest_runs SET state = 'completed', settled_at = now() WHERE id = %s",
            (w["run"],),
        )
        call = "SELECT terminalize_run(%s, %s, 'partial', NULL)"
        for capability in (GUESS, None):
            x.refuses(conn, DENIED, "capability does not match", call, (w["run"], capability))
        _settle_all(conn, w)
        conn.execute(
            "SELECT terminalize_run(%s, %s, 'completed', NULL)", (w["run"], w["capability"])
        )
        assert conn.execute(
            "SELECT state, settled_at IS NOT NULL FROM backtest_runs WHERE id = %s", (w["run"],)
        ).fetchone() == ("completed", True)
        assert (
            ev.count(
                conn,
                "backtest_runs r JOIN run_leases l ON l.run_id = r.id",
                "r.is_terminal AND l.superseded_at IS NULL",
            )
            == 0
        )
        x.refuses(
            conn,
            STATE,
            "holds no current lease",
            "INSERT INTO backtest_results (run_id, metric, epoch, numerator, denominator, value, "
            "method_version, computed_at) VALUES (%s, 'late', 1, 1, 1, 1, 'm', now())",
            (w["run"],),
        )
        assert (
            ev.count(conn, "run_case_results", "run_id = %s", (w["run"],)) == 2
        )  # retained (C-14)


@pytest.mark.path("201", "rejection")
@pytest.mark.path("202", "rejection")
@pytest.mark.path("85", "rejection")
@pytest.mark.path("204", "rejection")
@pytest.mark.req("PROC-02", level="foundation")
def test_c3_completed_is_earned_per_run_and_terminalization_happens_once(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        other_run = ev.run(conn, w["analyst"], w["dataset"])
        other_cap = ev.lease(conn, other_run)
        ev.case_job(
            conn, {**w, "run": other_run, "capability": other_cap}, str(w["discrepancies"][0])
        )
        _settle_all(conn, w)  # run A: every case settled; run B: one case unsettled
        conn.execute(
            "SELECT terminalize_run(%s, %s, 'completed', NULL)", (w["run"], w["capability"])
        )
        x.refuses(
            conn,
            STATE,
            f"run {other_run} has 1 unsettled case",
            "SELECT terminalize_run(%s, %s, 'completed', NULL)",
            (other_run, other_cap),
        )
        conn.execute("SELECT terminalize_run(%s, %s, 'partial', NULL)", (other_run, other_cap))
        x.refuses(
            conn,
            STATE,
            "is partial, not running",
            "SELECT terminalize_run(%s, %s, 'partial', NULL)",
            (other_run, other_cap),
        )
        queued = ev.run(conn, w["analyst"], w["dataset"])
        x.refuses(
            conn,
            STATE,
            "is queued, not running",
            "SELECT terminalize_run(%s, %s, 'failed', 'x')",
            (queued, other_cap),
        )
        assert conn.execute(
            "SELECT state FROM backtest_runs WHERE id = ANY(%s) ORDER BY id",
            ([w["run"], other_run],),
        ).fetchall() == [("completed",), ("partial",)]


@pytest.mark.path("85", "race")
def test_race_completion_waiting_on_the_last_case_result_sees_it(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        for d in w["discrepancies"]:
            ev.case_job(conn, w, str(d))
        conn.execute(
            "SELECT record_case_result(%s, %s, %s, 'unresolved')",
            (w["run"], w["capability"], str(w["discrepancies"][0])),
        )
    last = Worker(
        url,
        "SELECT record_case_result(%s, %s, %s, 'unresolved')",
        (w["run"], w["capability"], str(w["discrepancies"][1])),
    ).run_now()
    complete = Worker(
        url, "SELECT terminalize_run(%s, %s, 'completed', NULL)", (w["run"], w["capability"])
    ).start()
    wait_until_blocked(url, complete.pid)
    last.commit()
    complete.join()
    complete.commit()
    last.close(), complete.close()
    assert last.error is None and complete.error is None
    with connect(url, autocommit=True) as conn:
        assert conn.execute(
            "SELECT state FROM backtest_runs WHERE id = %s", (w["run"],)
        ).fetchone() == ("completed",)


@pytest.mark.path("199", "race")
@pytest.mark.path("200", "race")
@pytest.mark.path("203", "race")
@pytest.mark.path("205", "race")
def test_race_a48_terminalization_and_acquisition_serialise_without_deadlock(world):
    url, w = world
    terminate = Worker(
        url, "SELECT terminalize_run(%s, %s, 'partial', NULL)", (w["run"], w["capability"])
    ).run_now()
    acquire = Worker(url, "SELECT acquire_run_lease(%s, 'late', '1 hour')", (w["run"],)).start()
    late_write = Worker(
        url,
        "INSERT INTO backtest_results (run_id, metric, epoch, numerator, denominator, value, "
        "method_version, computed_at) VALUES (%s, 'late', 1, 1, 1, 1, 'm', now())",
        (w["run"],),
    ).start()
    wait_until_blocked(url, acquire.pid)
    wait_until_blocked(url, late_write.pid)
    terminate.commit()
    for worker in (acquire, late_write):
        worker.join()
        worker.rollback()
        worker.close()
    terminate.close()
    assert terminate.error is None
    assert isinstance(acquire.error, STATE) and "is partial, not running" in str(acquire.error)
    assert isinstance(late_write.error, STATE) and "holds no current lease" in str(late_write.error)
    with connect(url, autocommit=True) as conn:
        assert (
            ev.count(conn, "run_leases", "run_id = %s AND superseded_at IS NULL", (w["run"],)) == 0
        )


# --- privileges (A-28, A-29) ---------------------------------------------------------------------------


@pytest.mark.path("144", "rejection")
@pytest.mark.path("145", "rejection")
@pytest.mark.path("146", "rejection")
@pytest.mark.path("149", "rejection")
@pytest.mark.path("157", "rejection")
@pytest.mark.path("158", "rejection")
@pytest.mark.path("159", "rejection")
def test_a29_the_application_roles_hold_only_their_grants(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        for role in ("edgewise_app", "edgewise_worker"):
            conn.execute(f"SET ROLE {role}")
            try:
                x.refuses(
                    conn, DENIED, "permission denied", "SELECT capability_sha256 FROM run_leases"
                )
                assert conn.execute("SELECT run_id, epoch FROM run_leases").fetchall() == [
                    (w["run"], 1)
                ]
                for sql in (
                    "INSERT INTO run_case_results (run_id) VALUES (1)",
                    "UPDATE explanation_jobs SET prompt_ref = 'x'",
                    "UPDATE budget_ledger SET cap_cents = 1",
                    "DELETE FROM backtest_results",
                    "CREATE TABLE intruder (id int)",
                ):
                    x.refuses(conn, DENIED, "permission denied", sql)
            finally:
                conn.execute("RESET ROLE")
        conn.execute("SET ROLE edgewise_app")
        try:
            x.refuses(
                conn,
                DENIED,
                "permission denied for function acquire_run_lease",
                "SELECT acquire_run_lease(%s, 'x', '1 hour')",
                (w["run"],),
            )
            x.refuses(
                conn,
                DENIED,
                "permission denied for function terminalize_run",
                "SELECT terminalize_run(%s, %s, 'partial', NULL)",
                (w["run"], w["capability"]),
            )
        finally:
            conn.execute("RESET ROLE")
        owners = conn.execute(
            "SELECT DISTINCT pg_get_userbyid(c.relowner) FROM pg_class c "
            "WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r','v') "
            "AND c.relname <> 'alembic_version'"
        ).fetchall()
        assert owners == [("edgewise_owner",)]


def test_a29_every_definer_is_owned_by_edgewise_owner_with_a_pinned_search_path(world):
    url, _ = world
    with connect(url, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT p.proname, pg_get_userbyid(p.proowner), p.proconfig, "
            "has_function_privilege('public', p.oid, 'EXECUTE') FROM pg_proc p "
            "WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef"
        ).fetchall()
    assert len(rows) >= 25
    for name, owner, config, public_execute in rows:
        assert owner == "edgewise_owner", name
        assert config == ["search_path=pg_catalog, public"], (name, config)
        assert not public_execute, name


# --- the procedure-body checks (record §15, item 14) -----------------------------------------------------

_LOCK = re.compile(
    r"(?:FROM|UPDATE)\s+(backtest_runs|run_leases)\b[^;]*?(?:FOR\s+(?:UPDATE|SHARE)|SET)",
    re.IGNORECASE | re.DOTALL,
)


def lock_order_problems(script: str) -> list[str]:
    problems = []
    for statement in split_statements(script):
        match = re.match(r"CREATE (?:OR REPLACE )?FUNCTION (\w+)", statement)
        if not match:
            continue
        order = [m.group(1) for m in _LOCK.finditer(statement)]
        if (
            "run_leases" in order
            and "backtest_runs" in order
            and (order.index("run_leases") < order.index("backtest_runs"))
        ):
            problems.append(f"{match.group(1)}(): run_leases -> backtest_runs")
    return problems


def scoped_aggregate_problems(script: str) -> list[str]:
    problems = []
    for statement in split_statements(script):
        match = re.match(r"CREATE (?:OR REPLACE )?FUNCTION (\w+)\(([^)]*)\)", statement)
        if not match:
            continue
        identities = re.findall(r"\b(p_(?:run|job|dataset))\b", match.group(2))
        if not identities:
            continue
        for part in statement.split(";"):
            if "count(*)" in part and not any(i in part for i in identities):
                problems.append(f"{match.group(1)}(): count(*) with no identity predicate")
    return problems


_REVISION_2_9 = """CREATE FUNCTION terminalize_run(p_run bigint, p_capability text) RETURNS void
LANGUAGE plpgsql AS $fn$ DECLARE n int; BEGIN
  PERFORM 1 FROM run_leases WHERE run_id = p_run AND superseded_at IS NULL FOR UPDATE;
  PERFORM 1 FROM backtest_runs WHERE id = p_run FOR UPDATE;
  SELECT count(*) INTO n FROM run_case_inputs i WHERE NOT EXISTS (SELECT 1 FROM run_case_results r
    WHERE r.run_id = i.run_id);
END $fn$;"""


@pytest.mark.path("205", "rejection")
def test_a48_no_procedure_locks_the_lease_before_the_run_and_every_aggregate_is_scoped():
    script = record_ddl.mr_a_script() + record_ddl.mr_c_script()
    assert lock_order_problems(script) == []
    assert scoped_aggregate_problems(script) == []
    # a check that has never failed is not evidence: both fire on the revision-2.9 body
    assert lock_order_problems(_REVISION_2_9) == ["terminalize_run(): run_leases -> backtest_runs"]
    assert scoped_aggregate_problems(_REVISION_2_9) == [
        "terminalize_run(): count(*) with no identity predicate"
    ]
