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

DRIVERS: dict[tuple[str, str], MachineDriver] = {
    ("collection_sessions", "state"): SESSIONS,
    ("episodes", "state"): EPISODES,
}
