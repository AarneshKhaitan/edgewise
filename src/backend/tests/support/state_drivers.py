"""Per-machine drivers for the state-machine meta-test (WAVE-03-ACCEPTANCE §3.5, E-13).

The meta-test reads each machine's states from its CHECK constraint and the rules from the
registry; a driver is what lets it *exercise* them: create a row in a state, advance it, and touch
it without changing anything. A machine registered with no driver fails the meta-test.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

import psycopg

from tests.support import rows


@dataclass(frozen=True)
class MachineDriver:
    new: Callable[[psycopg.Connection, str], int]
    advance: Callable[[psycopg.Connection, int, str], None]
    touch_column: str  # a column a no-op UPDATE may set to itself (terminal-UPDATE check)
    refused: tuple[type[Exception], ...]  # what a refused transition or terminal write raises
    violators: dict[str, Callable[[psycopg.Connection], None]]
    violation_refused: tuple[type[Exception], ...]  # what a violated entry predicate raises


TRANSITION_REFUSED = (psycopg.errors.ObjectNotInPrerequisiteState, psycopg.errors.RestrictViolation)


def _violate_sealed_predicate(conn: psycopg.Connection) -> None:
    """Make the sealing precondition false, then try to seal."""
    sid, pid = rows.new_session(conn, "active"), rows.new_provider(conn)
    rows.new_result(conn, rows.new_attempt(conn, sid, pid), sid, "ok")  # an ok result, no response
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    rows.advance(conn, sid, "sealed")


SESSIONS = MachineDriver(
    new=rows.new_session,
    advance=rows.advance,
    touch_column="planned_end",
    refused=TRANSITION_REFUSED,
    violators={"sealed_requires_every_ok_response": _violate_sealed_predicate},
    violation_refused=TRANSITION_REFUSED,
)


def _new_episode(conn: psycopg.Connection, state: str) -> int:
    from tests.integration.g3a.test_0008_derivation_layer import _mapped_snapshot

    data = _mapped_snapshot(conn)
    derivation, event, outcome = data[3], data[4], data[6]["home"]
    scope = conn.execute(
        "INSERT INTO detector_scopes(scope_key,derivation_id,run_id,created_at) "
        "VALUES (%s,%s,NULL,now()) RETURNING id",
        (f"driver-{uuid.uuid4().hex[:8]}", derivation),
    ).fetchone()[0]
    episode = conn.execute(
        "INSERT INTO episodes(scope_id,event_id,canonical_outcome_id,is_live,state,opened_at,"
        "opened_seq,threshold_ref,screening_label) "
        "VALUES (%s,%s,%s,true,'open',now(),1,'driver','experimental') RETURNING id",
        (scope, event, outcome),
    ).fetchone()[0]
    if state != "open":
        _advance_episode(conn, episode, state)
    return episode


def _advance_episode(conn: psycopg.Connection, episode: int, to_state: str) -> None:
    if to_state == "closed":
        conn.execute(
            "UPDATE episodes SET state='closed', closed_at=opened_at, closed_seq=opened_seq, "
            "close_reason='scope_finalized' WHERE id=%s",
            (episode,),
        )
    else:
        conn.execute(
            "UPDATE episodes SET state=%s, closed_at=NULL, closed_seq=NULL, close_reason=NULL "
            "WHERE id=%s",
            (to_state, episode),
        )


def _violate_close_fields(conn: psycopg.Connection) -> None:
    """Close an episode without its close fields."""
    episode = _new_episode(conn, "open")
    conn.execute("UPDATE episodes SET state='closed' WHERE id=%s", (episode,))


EPISODES = MachineDriver(
    new=_new_episode,
    advance=_advance_episode,
    touch_column="consecutive_below",
    refused=TRANSITION_REFUSED,
    violators={"closed_requires_close_fields": _violate_close_fields},
    violation_refused=(psycopg.errors.CheckViolation,),
)


def _new_job(conn: psycopg.Connection, state: str) -> int:
    """A live explanation job in `state`, reached through the record's procedures."""
    from tests.support import explain as x

    x.ensure_money(conn)
    built = x.bound_job(conn)
    job = built["job"]
    if state == "deferred":
        x.transition(conn, job, "deferred", "budget_exhausted")
    elif state != "queued":
        x.transition(conn, job, "running")
        if state == "failed":
            x.transition(conn, job, "failed")
        elif state == "done":
            attempt = x.ok_attempt(conn, job, x.PRICE_REF)
            x.commit(conn, job, attempt, citations=built["items"][:1])
    return job


def _advance_job(conn: psycopg.Connection, job: int, to_state: str) -> None:
    """Set the state with every CHECK-bound column consistent, so only the lifecycle can refuse."""
    conn.execute(
        "UPDATE explanation_jobs SET state = %(s)s, "
        "settled_at = CASE WHEN %(s)s IN ('done','failed','deferred') THEN now() END, "
        "defer_reason = CASE WHEN %(s)s = 'deferred' THEN 'budget_exhausted' END WHERE id = %(j)s",
        {"s": to_state, "j": job},
    )


def _violate_done_requires_ok(conn: psycopg.Connection) -> None:
    """A running job with no ok attempt result, moved to done."""
    job = _new_job(conn, "running")
    _advance_job(conn, job, "done")


JOBS = MachineDriver(
    new=_new_job,
    advance=_advance_job,
    touch_column="prompt_ref",
    refused=TRANSITION_REFUSED,
    violators={"done_requires_ok_result": _violate_done_requires_ok},
    violation_refused=TRANSITION_REFUSED,
)

_EVALUATION: dict[str, tuple[int, int, list[int]]] = {}


def _evaluation(conn: psycopg.Connection) -> tuple[int, int, list[int]]:
    """(privileged analyst, frozen dataset, discrepancies), built once per database: real
    detector output is slow to make, and every run and dataset row may share it."""
    from tests.support import evaluation as ev
    from tests.support import explain as x

    name = conn.info.dbname
    if name not in _EVALUATION:
        url = conn.info.dsn
        if "password" not in url and conn.info.password:
            url += f" password={conn.info.password}"
        ids = ev.discrepancies(url)
        analyst = x.human(conn, privileged=True)
        _EVALUATION[name] = (analyst, ev.dataset(conn, analyst, [ev.case(i) for i in ids]), ids)
    return _EVALUATION[name]


RUN_TERMINAL = ("completed", "partial", "failed", "aborted")


def _advance_run(conn: psycopg.Connection, run: int, to_state: str) -> None:
    """Set the state with every CHECK-bound column consistent, so only the lifecycle can refuse."""
    conn.execute(
        "UPDATE backtest_runs SET state = %(s)s, "
        "settled_at = CASE WHEN %(s)s = ANY(%(t)s) THEN now() END, "
        "failure_reason = CASE WHEN %(s)s IN ('failed', 'aborted') THEN 'driver' END "
        "WHERE id = %(r)s",
        {"s": to_state, "t": list(RUN_TERMINAL), "r": run},
    )


def _new_run(conn: psycopg.Connection, state: str) -> int:
    """A run created through create_backtest_run (final manifest), then moved along the matrix."""
    from tests.support import evaluation as ev

    analyst, dataset, _ = _evaluation(conn)
    run = ev.run(conn, analyst, dataset)
    if state == "aborted":
        _advance_run(conn, run, "aborted")
    elif state != "queued":
        _advance_run(conn, run, "running")
        if state != "running":
            _advance_run(conn, run, state)
    return run


def _violate_final_manifest(conn: psycopg.Connection) -> None:
    """A queued run whose manifest is still open, moved to running."""
    analyst, dataset, _ = _evaluation(conn)
    run = conn.execute(
        "INSERT INTO backtest_runs (requested_by, dataset_id, state, requested_at, cutoff_at, "
        "detector_method, threshold_ref, metric_method) "
        "VALUES (%s, %s, 'queued', now(), now(), 'd', 't', 'm') RETURNING id",
        (analyst, dataset),
    ).fetchone()[0]
    conn.execute("INSERT INTO run_input_manifests (run_id) VALUES (%s)", (run,))
    _advance_run(conn, run, "running")


RUNS = MachineDriver(
    new=_new_run,
    advance=_advance_run,
    touch_column="note",
    refused=TRANSITION_REFUSED,
    violators={"running_requires_a_final_manifest": _violate_final_manifest},
    violation_refused=TRANSITION_REFUSED,
)


def _advance_dataset(conn: psycopg.Connection, dataset: int, to_state: str) -> None:
    conn.execute(
        "UPDATE eval_datasets SET state = %(s)s, "
        "frozen_at = CASE WHEN %(s)s = 'frozen' THEN now() END, "
        "manifest_sha256 = CASE WHEN %(s)s = 'frozen' THEN sha256('driver'::bytea) END "
        "WHERE id = %(d)s",
        {"s": to_state, "d": dataset},
    )


def _new_dataset(conn: psycopg.Connection, state: str) -> int:
    from tests.support import evaluation as ev

    analyst, _, ids = _evaluation(conn)
    return ev.dataset(conn, analyst, [ev.case(ids[0])], freeze=state == "frozen")


def _violate_frozen_digest(conn: psycopg.Connection) -> None:
    """A draft frozen with no manifest digest."""
    dataset = _new_dataset(conn, "draft")
    conn.execute(
        "UPDATE eval_datasets SET state = 'frozen', frozen_at = now() WHERE id = %s", (dataset,)
    )


DATASETS = MachineDriver(
    new=_new_dataset,
    advance=_advance_dataset,
    touch_column="case_method",
    refused=TRANSITION_REFUSED,
    violators={"frozen_requires_its_digest": _violate_frozen_digest},
    violation_refused=(psycopg.errors.CheckViolation,),
)

DRIVERS: dict[tuple[str, str], MachineDriver] = {
    ("collection_sessions", "state"): SESSIONS,
    ("episodes", "state"): EPISODES,
    ("explanation_jobs", "state"): JOBS,
    ("backtest_runs", "state"): RUNS,
    ("eval_datasets", "state"): DATASETS,
}
