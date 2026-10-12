"""Explanation jobs: identity, cutoffs, the transition matrix and the fail-closed replay rule.

WAVE-04-ACCEPTANCE §4.1, §4.1a, §2.2 (decision 3); paths 74, 76, 79, 96, 109, 110, 171–173, 181,
182, 208, 209. Every refusal names the constraint or trigger message that fired; every acceptance
counts the rows it left.
"""

from __future__ import annotations

import psycopg
import pytest

from tests.support import explain as x

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("FR-16", "VAL-03", level="foundation"),
]

CHECK, FK, UNIQUE = (
    psycopg.errors.CheckViolation,
    psycopg.errors.ForeignKeyViolation,
    psycopg.errors.UniqueViolation,
)
STATE = psycopg.errors.ObjectNotInPrerequisiteState
APPEND = psycopg.errors.RestrictViolation
DENIED = psycopg.errors.InsufficientPrivilege


@pytest.fixture
def conn(fresh_db):
    with psycopg.connect(fresh_db, autocommit=True) as c:
        x.money_world(c)
        yield c


@pytest.mark.path("74", "rejection")
def test_one_live_job_per_revision_and_any_number_of_replay_jobs(conn):
    episode = x.episode_revision(conn)
    live = x.live_job(conn, episode=episode)
    assert x.live_job(conn, episode=episode) == live  # creation is idempotent, not a second row
    x.refuses(
        conn,
        UNIQUE,
        "uq_live_explanation_job",
        "INSERT INTO explanation_jobs "
        "(episode_id, episode_revision, requested_by, state, cutoff_at, system_budget_ref, "
        "account_budget_ref, prompt_ref, model_ref, schema_ref, created_at) "
        "SELECT episode_id, episode_revision, requested_by, 'queued', cutoff_at, "
        "system_budget_ref, account_budget_ref, prompt_ref, model_ref, schema_ref, now() "
        "FROM explanation_jobs WHERE id = %s",
        (live,),
    )
    x.replay_job(conn, episode=episode)
    x.replay_job(conn, episode=episode)
    assert x.count(conn, "explanation_jobs") == 3
    assert x.count(conn, "explanation_jobs", "run_id IS NULL") == 1


@pytest.mark.path("76", "rejection")
def test_deferred_needs_a_listed_reason(conn):
    job = x.live_job(conn)
    x.refuses(
        conn,
        CHECK,
        "explanation_jobs_deferred_has_reason",
        "SELECT transition_explanation_job(%s, NULL, 'deferred', NULL)",
        (job,),
    )
    x.refuses(
        conn,
        CHECK,
        "explanation_jobs_defer_reason_listed",
        "SELECT transition_explanation_job(%s, NULL, 'deferred', 'because')",
        (job,),
    )
    x.transition(conn, job, "deferred", "budget_exhausted")
    assert conn.execute(
        "SELECT state, defer_reason FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone() == ("deferred", "budget_exhausted")


@pytest.mark.path("79", "rejection")
def test_run_cutoff_agrees_with_run_id_and_every_job_has_a_cutoff(conn):
    x.refuses(
        conn,
        CHECK,
        "explanation_jobs_run_cutoff_iff_run",
        "INSERT INTO explanation_jobs (episode_id, episode_revision, requested_by, state, "
        "cutoff_at, run_cutoff_at, system_budget_ref, account_budget_ref, prompt_ref, model_ref, "
        "schema_ref, created_at) SELECT %s, 1, %s, 'queued', %s, %s, %s, %s, 'p', 'm', 's', now()",
        (
            x.episode_revision(conn)[0],
            x.system_analyst(conn),
            x.CUTOFF,
            x.CUTOFF,
            x.SYSTEM_REF,
            x.ACCOUNT_REF,
        ),
    )
    run = x.run_fixture(conn)
    with pytest.raises(CHECK, match="explanation_jobs_run_cutoff_iff_run"):
        x.direct_job(conn, run_id=run["run"], epoch=1)  # historical with no run cutoff
    with pytest.raises(psycopg.errors.NotNullViolation, match="cutoff_at"):
        x.direct_job(conn, cutoff_at=None)
    x.replay_job(conn, run=run)
    assert x.count(conn, "explanation_jobs", "run_id = %s", (run["run"],)) == 1


@pytest.mark.path("96", "rejection")
def test_a_historical_job_cannot_look_past_its_run_cutoff(conn):
    run = x.run_fixture(conn)
    with pytest.raises(CHECK, match="explanation_jobs_within_run_cutoff"):
        x.replay_job(conn, run=run, cutoff_at=x.AFTER)
    x.replay_job(conn, run=run, cutoff_at=x.BEFORE)  # a case may be earlier than its run
    assert x.count(conn, "explanation_jobs", "run_id = %s", (run["run"],)) == 1


@pytest.mark.path("109", "rejection")
def test_one_system_ledger_and_one_account_ledger_per_analyst(conn):
    x.refuses(
        conn,
        UNIQUE,
        "uq_system_budget",
        "INSERT INTO budget_ledger (budget_ref, scope, cap_cents, daily_calls_cap, updated_at) "
        "VALUES ('sys2', 'system', 10, 1, now())",
    )
    x.refuses(
        conn,
        UNIQUE,
        "uq_account_budget",
        "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, daily_calls_cap, "
        "updated_at) VALUES ('acc2', 'account', %s, 10, 1, now())",
        (x.system_analyst(conn),),
    )
    conn.execute(
        "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, daily_calls_cap, "
        "updated_at) VALUES ('acc-human', 'account', %s, 10, 1, now())",
        (x.human(conn),),
    )
    assert x.count(conn, "budget_ledger") == 3


@pytest.mark.path("110", "rejection")
def test_a_budget_slot_names_a_ledger_of_its_own_scope(conn):
    with pytest.raises(FK, match="explanation_jobs_system_budget_ref_system_scope_fkey"):
        x.direct_job(conn, system_budget_ref=x.ACCOUNT_REF)
    with pytest.raises(FK, match="explanation_jobs_account_budget_ref_account_scope_fkey"):
        x.direct_job(conn, account_budget_ref=x.SYSTEM_REF)
    x.direct_job(conn)
    assert x.count(conn, "explanation_jobs") == 1


@pytest.mark.req("RES-01", level="foundation")
def test_a23_a_live_job_is_attributed_to_the_system_analyst_and_its_own_ledger(conn):
    job = x.live_job(conn)
    assert conn.execute(
        "SELECT requested_by FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone()[0] == x.system_analyst(conn)
    human = x.human(conn)
    conn.execute(
        "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, daily_calls_cap, "
        "updated_at) VALUES ('acc-other', 'account', %s, 10, 1, now())",
        (human,),
    )
    episode = x.episode_revision(conn)
    x.refuses(
        conn,
        FK,
        "does not belong to the requesting analyst",
        "SELECT create_live_explanation_job(%s, %s, %s, %s, 'acc-other', 'p', 'm', 's')",
        (*episode, x.CUTOFF, x.SYSTEM_REF),
    )
    assert x.count(conn, "explanation_jobs") == 1


@pytest.mark.path("208", "rejection")
def test_a_job_is_born_queued_with_no_retries(conn):
    with pytest.raises(STATE, match="created queued"):
        x.direct_job(conn, state="running")
    with pytest.raises(STATE, match="created queued"):
        x.direct_job(conn, retry_count=1)
    x.direct_job(conn)
    assert x.count(conn, "explanation_jobs", "state = 'queued'") == 1


@pytest.mark.path("171", "rejection")
def test_only_matrix_transitions_are_legal(conn):
    job = x.live_job(conn)
    x.refuses(
        conn,
        STATE,
        "illegal job transition queued -> failed",
        "UPDATE explanation_jobs SET state = 'failed', settled_at = now() WHERE id = %s",
        (job,),
    )
    x.transition(conn, job, "running")
    x.transition(conn, job, "failed")
    assert conn.execute("SELECT state FROM explanation_jobs WHERE id = %s", (job,)).fetchone() == (
        "failed",
    )


@pytest.mark.path("172", "rejection")
def test_done_requires_an_ok_result_and_a_committed_explanation(conn):
    built = x.running_job(conn)
    job = built["job"]
    x.refuses(
        conn,
        STATE,
        "cannot be done without an ok attempt result",
        "UPDATE explanation_jobs SET state = 'done', settled_at = now() WHERE id = %s",
        (job,),
    )
    attempt = x.ok_attempt(conn, job, x.PRICE_REF)
    at_commit = psycopg.errors.IntegrityConstraintViolation
    with pytest.raises(at_commit, match="no committed explanation"), conn.transaction():
        conn.execute(
            "UPDATE explanation_jobs SET state = 'done', settled_at = now() WHERE id = %s",
            (job,),
        )
    x.commit(conn, job, attempt, citations=built["items"][:1])
    assert x.count(conn, "explanations", "job_id = %s", (job,)) == 1


@pytest.mark.path("173", "rejection")
def test_terminal_jobs_are_frozen_and_retries_are_bounded(conn):
    job = x.live_job(conn)
    x.transition(conn, job, "deferred", "budget_exhausted")
    x.refuses(
        conn,
        STATE,
        "is terminal",
        "UPDATE explanation_jobs SET prompt_ref = 'x' WHERE id = %s",
        (job,),
    )
    x.refuses(conn, STATE, "terminal job", "DELETE FROM explanation_jobs WHERE id = %s", (job,))
    retried = x.running_job(conn)["job"]
    for _ in range(3):
        x.transition(conn, retried, "queued")
        x.transition(conn, retried, "running")
    x.refuses(
        conn,
        CHECK,
        "explanation_jobs_retry_bound",
        "SELECT transition_explanation_job(%s, NULL, 'queued', NULL)",
        (retried,),
    )
    assert conn.execute(
        "SELECT retry_count, state FROM explanation_jobs WHERE id = %s", (retried,)
    ).fetchone() == (3, "running")


@pytest.mark.path("181", "rejection")
def test_retry_count_moves_only_on_a_retry_and_only_by_one(conn):
    job = x.live_job(conn)
    x.refuses(
        conn,
        STATE,
        "may change only on running -> queued",
        "UPDATE explanation_jobs SET state = 'running', retry_count = 1 WHERE id = %s",
        (job,),
    )
    x.refuses(
        conn,
        STATE,
        "attempted queued -> queued",
        "UPDATE explanation_jobs SET retry_count = 1 WHERE id = %s",
        (job,),
    )
    x.transition(conn, job, "running")
    x.refuses(
        conn,
        STATE,
        "must increase by exactly one",
        "UPDATE explanation_jobs SET state = 'queued', retry_count = 2 WHERE id = %s",
        (job,),
    )
    x.refuses(
        conn,
        STATE,
        "a retry must increment",
        "UPDATE explanation_jobs SET state = 'queued' WHERE id = %s",
        (job,),
    )
    x.transition(conn, job, "queued")
    assert conn.execute(
        "SELECT retry_count FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone() == (1,)


@pytest.mark.path("182", "rejection")
def test_the_transition_matrix_is_frozen_policy(conn):
    x.refuses(
        conn,
        APPEND,
        "append-only",
        "INSERT INTO explanation_job_transitions VALUES ('done', 'queued')",
    )
    x.refuses(
        conn,
        APPEND,
        "append-only",
        "UPDATE explanation_job_transitions SET to_state = 'done' WHERE from_state = 'queued'",
    )
    x.refuses(conn, APPEND, "append-only", "DELETE FROM explanation_job_transitions")
    for role in ("edgewise_app", "edgewise_worker"):
        conn.execute(f"SET ROLE {role}")
        try:
            x.refuses(
                conn,
                DENIED,
                "permission denied",
                "INSERT INTO explanation_job_transitions VALUES ('done', 'queued')",
            )
        finally:
            conn.execute("RESET ROLE")
    assert x.count(conn, "explanation_job_transitions") == 6


@pytest.mark.req("REP-03", level="foundation")
@pytest.mark.path("209", "rejection")
def test_replay_work_needs_the_current_lease_capability(conn):
    """Path 209, restated by MR-C: no capability, or a guessed one, is refused by every procedure."""
    replay = x.replay_job(conn)
    snap = x.snapshot(conn, [x.evidence_item(conn)[0]])
    pkt = x.packet(conn)
    guessed = "ab" * 32
    calls = [
        ("SELECT bind_job_evidence(%s, %s, %s)", (replay, snap, pkt)),
        ("SELECT transition_explanation_job(%s, %s, 'running', NULL)", (replay, guessed)),
        (
            "SELECT begin_attempt(%s, %s, 'a', 'd', %s, %s, 4096, 256, '5 minutes')",
            (replay, guessed, x.sha(b"r"), x.PRICE_REF),
        ),
        ("SELECT settle_attempt(%s, 1, %s, 'ok', NULL, 1, 'stop', 1, 1, NULL)", (replay, guessed)),
        (
            "SELECT commit_explanation(%s, %s, 1, 'unresolved', NULL, 'n', '[]'::jsonb)",
            (replay, guessed),
        ),
    ]
    for sql, params in calls:
        x.refuses(conn, DENIED, "capability does not match", sql, params)
    assert conn.execute(
        "SELECT state FROM explanation_jobs WHERE id = %s", (replay,)
    ).fetchone() == ("queued",)
    assert x.count(conn, "explanation_job_evidence", "job_id = %s", (replay,)) == 0
    live = x.running_job(conn)["job"]  # the live path is unaffected
    assert conn.execute("SELECT state FROM explanation_jobs WHERE id = %s", (live,)).fetchone() == (
        "running",
    )
